// SPDX-License-Identifier: AGPL-3.0-or-later
// A software Graphics Synthesizer: the chip's 4 MB of local memory, its transfers, and its triangles, sprites, lines and points
// drawn pixel by pixel as the hardware's public documentation describes them.
//
// The game's frame depends on what the memory holds, not only on what is drawn: it counts its shadow volumes in the green channel,
// moves channels by drawing the 32-bit frame as 16-bit pixels, tests the destination's alpha, looks the frame's alpha up in a CLUT,
// and masks single bits. A renderer that turns packets into GPU draws has no such memory, so this one is what the program shows.
//
// Primitives are queued while they draw into the same buffers, then drawn in bands of lines on a few threads. Not thread-safe: the
// caller keeps gif() and read() apart. Not done: antialiasing (AA1), dithering, SCANMSK, trilinear filtering (the nearest level is
// used), and transfers from local memory to the host.
#pragma once

#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <vector>

#include "renderer/gs.h"

namespace sly2::host {

inline constexpr std::size_t kGsMemoryBytes = 4 * 1024 * 1024;

class GsDrawer;
class TextureCheck;

class SoftwareGs {
public:
    using Palette = std::array<std::uint32_t, 256>;
    struct Vertex {
        std::int32_t x = 0, y = 0;  // 12.4, from the drawing offset on
        std::uint32_t z = 0;
        std::uint8_t rgba[4] = {0, 0, 0, 0};
        std::uint8_t fog = 0;
        float s = 0, t = 0, q = 1;
        std::int32_t u = 0, v = 0;  // 12.4
    };
    // The registers there are two of.
    struct Context {
        std::uint64_t tex0 = 0, tex1 = 0, clamp = 0, xyoffset = 0, scissor = 0, alpha = 0, test = 0, frame = 0, zbuf = 0, miptbp1 = 0, miptbp2 = 0;
        bool fba = false;
    };
    // Everything a pixel of a primitive depends on besides its vertices.
    struct State {
        std::uint32_t frame_block, frame_width, frame_mask, depth_block;
        std::uint8_t frame_psm, depth_psm;
        bool depth_write, textured, fogged, blended, smooth, texel_coordinates, take_texture_alpha, clamp_colour, alpha_gate, set_alpha_bit;
        int scissor_x0, scissor_x1, scissor_y0, scissor_y1;
        openrac::renderer::gs::Test test;
        openrac::renderer::gs::Alpha alpha;
        openrac::renderer::gs::Tfx function;
        std::uint32_t fog_colour;
        std::uint8_t texture_psm, wrap_s, wrap_t;
        std::uint32_t level_block[7], level_width[7];
        int width_bits, height_bits, last_level;
        bool fixed_level, linear_near, linear_far, levels_far;
        bool one_level;  // every distance reads the texture's first level with the same filter
        int level_shift;
        float level_bias;
        int minimum_u, maximum_u, minimum_v, maximum_v;
        std::uint8_t alpha_zero, alpha_one;
        bool black_transparent;
        std::uint32_t palette;  // index into palettes_
    };
    struct Primitive {
        std::uint32_t state;
        openrac::renderer::gs::PrimKind kind;
        int first_line, last_line;
        Vertex vertices[3];
    };

    SoftwareGs();

    // From now on `drawer` draws the primitives, and the memory holds only what is transferred into it.
    void set_drawer(GsDrawer* drawer) { drawer_ = drawer; }

    // Four bytes of the memory, by their number, without drawing what is gathered.
    std::uint32_t word(std::uint32_t index) const;

    // A level of a state's texture as RGBA, line after line.
    void read_texture(const State& state, const Palette& palette, int level, std::uint32_t* colours) const;

    // GIF tags and their data, in whole quadwords; a tag's data may go on in the next call.
    void gif(const void* data, std::size_t bytes);
    // One register write, as an A+D pair carries it.
    void write_register(std::uint8_t address, std::uint64_t value);

    // Primitives are gathered to be drawn together: this draws the ones gathered so far (read() and peek() do it themselves).
    void draw_queued() { flush(); }

    // A rectangle of a buffer (its base in 256-byte blocks, its width in 64 pixels) as RGBA bytes, top row first, alpha 255.
    void read(std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, int x, int y, int width, int height, std::uint8_t* rgba);
    // A pixel as the memory holds it, for tests: its raw bits in the format's size.
    std::uint32_t peek(std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, int x, int y);

    // The whole local memory, as it is once the gathered primitives are drawn.
    std::uint8_t* memory() {
        flush();
        return memory_.get();
    }

    // The same without drawing what is gathered: for a buffer that nothing gathered draws into, from any thread.
    void read_drawn(std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, int x, int y, int width, int height, std::uint8_t* rgba) const;

    std::uint64_t primitives() const { return primitives_.load(std::memory_order_relaxed); }  // drawn since the start; from any thread

private:
    struct Source {
        std::uint8_t rgba[4];
        std::uint8_t fog;
        float s, t, q;
    };
    // A pixel of the buffers a primitive may change, as it is before.
    struct Pixel {
        std::uint32_t z, depth_index, frame_index;
        std::uint32_t raw, destination;  // of the frame: as the memory has it, and as 32 bits
    };
    struct Target;

    void packed(std::uint32_t descriptor, std::uint64_t low, std::uint64_t high);
    void kick(bool draw);
    void emit(const Vertex& first, const Vertex& second, const Vertex& third, openrac::renderer::gs::PrimKind kind);
    bool make_state();
    void load_clut(std::uint64_t tex0);
    std::uint32_t make_palette(std::uint8_t psm, std::uint8_t clut_psm, std::uint32_t offset);
    void begin_transfer(std::uint32_t direction);
    void transfer_data(const std::uint8_t* data, std::size_t bytes);
    void write_upload();
    void move_local();
    void tell_written(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, std::size_t left, std::size_t top, std::size_t width, std::size_t height);

    void flush();
    bool separate_texture(int first_line, int last_line);
    void draw_band(int first_line, int last_line);
    void draw_triangle(const Primitive& primitive, const State& state, int first_line, int last_line);
    void draw_sprite(const Primitive& primitive, const State& state, int first_line, int last_line);
    void draw_line(const Primitive& primitive, const State& state, int first_line, int last_line);
    bool visible(const State& state, const Target& target, int x, std::uint32_t z, Pixel& pixel) const;
    void shade(const State& state, const Pixel& pixel, const Source& source);
    std::uint32_t sample(const State& state, float u, float v, float q) const;
    static int wrapped(int at, int bits, int level, std::uint8_t mode, int low, int high);
    void texels(const State& state, int level, int v, const int (&u)[2], int count, std::uint32_t* colours) const;

    std::uint32_t get(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int x, int y) const;
    static std::uint32_t get_from(const std::uint8_t* memory, std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int x, int y);
    void put(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int x, int y, std::uint32_t value);

    std::unique_ptr<std::uint8_t[]> memory_;
    std::unique_ptr<std::uint8_t[]> texture_copy_;      // see separate_texture
    const std::uint8_t* texture_memory_ = nullptr;      // what the queued primitives read their texels from
    Context context_[2];
    std::uint64_t prim_ = 0, prmode_ = 0, texa_ = 0, fogcol_ = 0, texclut_ = 0;
    bool use_prim_ = true, clamp_colour_ = true, alpha_gate_ = false;
    std::uint64_t bitbltbuf_ = 0, trxpos_ = 0, trxreg_ = 0;
    std::vector<std::uint8_t> upload_;
    std::size_t upload_bytes_ = 0;  // expected; 0 when no transfer is open
    std::size_t upload_pixels_ = 0;  // written so far
    std::array<std::uint16_t, 512> clut_{};
    std::uint32_t cbp0_ = 0xFFFFFFFF, cbp1_ = 0xFFFFFFFF;

    Vertex current_;
    float packed_q_ = 1;  // the Q of the tag's last packed ST: the next packed RGBAQ takes it
    Vertex queue_[3];
    int queued_ = 0;

    // the GIF tag being read
    openrac::renderer::gs::GifTag tag_{};
    std::uint32_t tag_left_ = 0;   // quadwords
    std::uint32_t tag_register_ = 0;  // the next register, of nloop * nreg

    bool state_dirty_ = true, palette_dirty_ = true, state_visible_ = false;
    std::uint64_t palette_key_ = ~std::uint64_t{0};
    std::vector<State> states_;
    std::vector<Palette> palettes_;
    std::vector<Primitive> primitives_queue_;
    int queued_lines_ = 0;  // the lines of the buffers they reach
    bool serial_ = false;  // the batch may read what it draws, so it has one state only
    std::atomic<std::uint64_t> primitives_{0};
    GsDrawer* drawer_ = nullptr;
    std::shared_ptr<TextureCheck> check_;  // null unless SLY2_TRACE_TEXTURES is set
};

// The 8 KiB pages of the memory a buffer's lines are in.
struct GsPages {
    std::uint32_t first, count;
};
GsPages gs_pages(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int first_line, int last_line);
// Those of one line's pixels from `first` to `last`.
GsPages gs_line_pages(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int line, int first, int last);
// The number of a pixel in the memory, counted in pixels of the format's size.
std::uint32_t gs_pixel_index(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int x, int y);

// Draws in the software GS's place (gpu_gs.h).
class GsDrawer {
public:
    virtual ~GsDrawer() = default;
    // Primitives in their order; each names its state, and a state its palette.
    virtual void draw(const SoftwareGs& gs, const std::vector<SoftwareGs::State>& states, const std::vector<SoftwareGs::Palette>& palettes,
                      const std::vector<SoftwareGs::Primitive>& primitives) = 0;
    // A transfer wrote to these pages.
    virtual void written(GsPages pages) = 0;
};

}  // namespace sly2::host

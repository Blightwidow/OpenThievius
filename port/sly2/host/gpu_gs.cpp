// SPDX-License-Identifier: AGPL-3.0-or-later
// The GS's primitives on the graphics card: see gpu_gs.h.

#include "gpu_gs.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <mutex>
#include <unordered_map>
#include <utility>

#include "renderer/gl.h"
#include "renderer/texture_pack.h"

namespace sly2::host {

namespace gs = openrac::renderer::gs;
namespace texture_pack = openrac::renderer::texture_pack;

namespace {

constexpr std::uint32_t kPages = 512, kMemory = 0, kDepth = 0xFFFFFFFF;  // the owners of a page that are not a buffer
constexpr std::uint32_t kTargetLines = 256;
constexpr std::uint64_t kKeptLists = 240;  // a texture that was not used for as many lists is given up
constexpr int kLiveChanges = 4;           // a texture whose texels change more often than this is a film or an effect: no pack for it
constexpr std::size_t kReplacementBytesPerList = std::size_t{16} << 20;  // of pack pictures sent to the card in a frame (OpenRAC's)

struct GpuVertex {
    float x, y, z;
    std::uint8_t rgba[4];
    float s, t, q;  // in texels, before the division by q
    float fog;
};

// Where a draw's texels come from.
enum class Texels : std::uint8_t {
    kNone,
    kMemory,      // a texture made from the memory
    kBuffer,      // a frame buffer, at the texture coordinates
    kSamePixel,   // a frame buffer, at the pixel that is drawn (and `offset_x`, `offset_y` console pixels from it)
    kHalves,      // 16-bit pixels laid over 32-bit ones, which moves one half of each pixel to the other
};
enum class Way : std::uint8_t {
    kBlend,  // OpenGL's blending does it
    kExact,  // the shader reads the pixel and writes the result
    kSum,    // what is added to a channel that wraps is summed up first
};
enum class AlphaPart : std::uint8_t { kAll, kPassing, kFailing };

// What a draw depends on besides its vertices.
struct Material {
    std::uint32_t target = 0, depth = 0;  // buffers, by their numbers
    std::uint32_t texture = 0, palette = 0, source = 0;
    std::uint32_t mask = 0, fog_colour = 0, half_mask = 0;
    std::uint32_t scissor[4] = {0, 0, 0, 0};  // left, top, right, bottom: inside
    std::int32_t offset_x = 0, offset_y = 0;
    std::int32_t region[4] = {0, 0, 0, 0};  // of the texture: minimum and maximum u, minimum and maximum v
    float texture_width = 1, texture_height = 1, level_bias = 0, level_scale = 0, last_level = 0;
    gs::Alpha alpha{};
    Texels texels = Texels::kNone;
    Way way = Way::kBlend;
    AlphaPart part = AlphaPart::kAll;
    gs::Tfx function = gs::Tfx::Modulate;
    gs::AlphaTest alpha_test = gs::AlphaTest::Always;
    gs::DepthTest depth_test = gs::DepthTest::Always;
    std::uint8_t alpha_reference = 0, wrap_s = 0, wrap_t = 0;
    bool take_texture_alpha = false, fogged = false, blended = false, clamp_colour = true, alpha_gate = false, set_alpha_bit = false;
    bool date = false, datm = false, colour_write = true, depth_write = false, linear_near = false, linear_far = false;
    bool one_by_one = false;  // a primitive reads what the one before it has drawn
    bool from_high = false, to_high = false;  // the halves
    bool replaced = false;  // the texture is a pack's picture, at its own size
    bool operator==(const Material&) const = default;
};

struct Command {
    enum Kind : std::uint8_t { kDraw, kBuffer, kTexture, kDeleteTexture, kFill, kShow } kind = kDraw;
    Material material;            // kDraw
    std::uint32_t first = 0, count = 0;  // vertices of a draw
    std::uint32_t number = 0;     // the buffer or the texture
    std::uint32_t width = 0, height = 0, levels = 1;  // kTexture with no levels: the card makes them
    std::int32_t x = 0, y = 0;    // kFill, kShow
    std::size_t pixels = 0;       // where in the list's pixels
    bool depth_buffer = false;    // kBuffer
};

struct List {
    std::vector<GpuVertex> vertices;
    std::vector<Command> commands;
    std::vector<std::uint32_t> pixels;
};

std::uint64_t mix(std::uint64_t hash, std::uint64_t value) {
    hash = (hash ^ value) * 0x9E3779B97F4A7C15;
    return hash ^ hash >> 32;
}

bool narrow(std::uint8_t psm) { return psm == gs::kPsmct16 || psm == gs::kPsmct16s || psm == gs::kPsmz16 || psm == gs::kPsmz16s; }
bool indexed(std::uint8_t psm) { return psm == gs::kPsmt8 || psm == gs::kPsmt4 || psm == gs::kPsmt8h || psm == gs::kPsmt4hl || psm == gs::kPsmt4hh; }
bool in_alpha(std::uint8_t psm) { return psm == gs::kPsmt8h || psm == gs::kPsmt4hl || psm == gs::kPsmt4hh; }

void tell(const char* what, std::uint32_t first, std::uint32_t second) {  // each once
    static std::map<const char*, bool> told;
    if (std::exchange(told[what], true)) return;
    std::fprintf(stderr, "[warn] GPU GS: %s (%#x, %#x)\n", what, first, second);
}

}  // namespace

struct GpuGs::Shared {
    std::mutex mutex;
    std::condition_variable taken;
    std::deque<std::unique_ptr<List>> ready;
    std::vector<std::unique_ptr<List>> empty;  // with their memory, to be used again
};

// ---- the software GS's side

struct GpuGs::Recorder {
    struct Buffer {
        std::uint32_t number, block, width, lines;
        bool depth;
    };
    struct Texture {
        std::uint32_t number;
        std::uint64_t written, used;
        std::uint8_t lowest_alpha;
        std::uint64_t texels = 0;  // the hash of what the memory had, with a pack or a dump folder
        int changes = 0;
        bool replaced = false, waiting = false;  // for the pack's picture of `texels`
    };

    std::unique_ptr<List> list = std::make_unique<List>();
    std::uint64_t lists = 0, writes = 0;
    std::uint32_t owner[kPages] = {};           // of each page
    std::uint64_t page_written[kPages] = {};    // by a transfer: the number of the write
    std::map<std::uint64_t, Buffer> buffers;    // by block, width and whether it is a depth buffer
    std::unordered_map<std::uint64_t, Texture> textures;
    std::uint32_t last_number = 0;
    std::size_t replacement_bytes = 0;  // in this list

    Buffer& buffer(std::uint32_t block, std::uint32_t width, bool depth) {
        const auto [found, added] = buffers.try_emplace(std::uint64_t{block} << 8 | width << 1 | (depth ? 1 : 0), Buffer{0, block, width, kTargetLines, depth});
        if (added) {
            found->second.number = ++last_number;
            Command command;
            command.kind = Command::kBuffer;
            command.number = last_number;
            command.width = width * 64;
            command.height = kTargetLines;
            command.depth_buffer = depth;
            list->commands.push_back(command);
            if (!depth)
                for (std::uint32_t page = 0; page < pages_of(found->second, 0, kTargetLines - 1).count; ++page)
                    if (owner[(block / 32 + page) % kPages] != kDepth && buffer_at(owner[(block / 32 + page) % kPages]) == nullptr) owner[(block / 32 + page) % kPages] = kMemory;
        }
        return found->second;
    }

    const Buffer* buffer_at(std::uint32_t number) const {
        for (const auto& [key, buffer] : buffers)
            if (buffer.number == number) return &buffer;
        return nullptr;
    }

    static GsPages pages_of(const Buffer& buffer, int first_line, int last_line) { return gs_pages(gs::kPsmct32, buffer.block, buffer.width, first_line, last_line); }

    // The pages a transfer wrote to since the buffer was drawn into come from the memory.
    void fill(const SoftwareGs& gs, const Buffer& buffer, int first_line, int last_line) {
        first_line = std::max(first_line, 0) / 32 * 32;
        last_line = std::min<int>(last_line, kTargetLines - 1);
        for (int line = first_line; line <= last_line; line += 32) {
            const GsPages pages = pages_of(buffer, line, line);
            const auto from_memory = [&](std::uint32_t page) { return page < buffer.width && owner[(pages.first + page) % kPages] == kMemory; };
            for (std::uint32_t first = 0; first < buffer.width; ++first) {
                if (!from_memory(first)) continue;
                std::uint32_t end = first + 1;
                while (from_memory(end)) ++end;
                Command command;
                command.kind = Command::kFill;
                command.number = buffer.number;
                command.x = static_cast<std::int32_t>(first * 64);
                command.y = line;
                command.width = (end - first) * 64;
                command.height = 32;
                command.pixels = list->pixels.size();
                list->pixels.resize(list->pixels.size() + std::size_t{command.width} * 32);
                std::uint32_t* to = &list->pixels[command.pixels];
                for (int row = 0; row < 32; ++row)
                    for (std::uint32_t x = 0; x < command.width; ++x)
                        *to++ = gs.word(gs_pixel_index(gs::kPsmct32, buffer.block, buffer.width, command.x + static_cast<int>(x), line + row));
                list->commands.push_back(command);
                own({pages.first + first, end - first}, buffer.number);
                first = end;
            }
        }
    }

    void own(GsPages pages, std::uint32_t by) {
        for (std::uint32_t page = 0; page < pages.count; ++page) owner[(pages.first + page) % kPages] = by;
    }

    // Sends the card the pack's picture a texture waits for, once it is read and this list has room for it. True when it is sent.
    bool send_replacement(Texture& texture) {
        if (!texture.waiting) return false;
        const texture_pack::Fetched fetched = texture_pack::fetch(texture.texels);
        if (fetched.loading) return false;
        if (!fetched.picture) {
            texture.waiting = false;
            return false;
        }
        const openrac::renderer::Rgba8Image& image = *fetched.picture;
        if (replacement_bytes != 0 && replacement_bytes + image.pixels.size() > kReplacementBytesPerList) return false;
        replacement_bytes += image.pixels.size();
        Command command;
        command.kind = Command::kTexture;
        command.number = texture.number;
        command.width = static_cast<std::uint32_t>(image.width);
        command.height = static_cast<std::uint32_t>(image.height);
        command.levels = 0;
        command.pixels = list->pixels.size();
        list->pixels.resize(command.pixels + image.pixels.size() / 4);
        std::memcpy(&list->pixels[command.pixels], image.pixels.data(), image.pixels.size());
        list->commands.push_back(command);
        texture.lowest_alpha = fetched.lowest_alpha;
        texture.waiting = false;
        texture.replaced = true;
        return true;
    }

    // Dumps the texels and takes the pack's picture of them. True when the card has, or is now sent, that picture.
    bool from_pack(const SoftwareGs& gs, const SoftwareGs::State& state, const SoftwareGs::Palette& palette, Texture& texture, bool added) {
        if (!texture_pack::active() || texture.changes > kLiveChanges) return false;
        openrac::renderer::Rgba8Image image(1 << state.width_bits, 1 << state.height_bits);
        std::vector<std::uint32_t> colours(std::size_t{1} << (state.width_bits + state.height_bits));
        gs.read_texture(state, palette, 0, colours.data());
        std::memcpy(image.pixels.data(), colours.data(), image.pixels.size());
        const std::uint64_t texels = texture_pack::image_hash(image);
        if (!added && texels == texture.texels) return texture.replaced || send_replacement(texture);
        texture.replaced = texture.waiting = false;
        if (!added && ++texture.changes > kLiveChanges) return false;
        texture.texels = texels;
        texture.waiting = true;
        texture_pack::dump(image, texels);
        return send_replacement(texture);
    }

    // The number of a texture with these texels, which is made when there is none yet or the memory changed.
    std::uint32_t texture(const SoftwareGs& gs, const SoftwareGs::State& state, const SoftwareGs::Palette& palette, std::uint8_t& lowest_alpha, bool& replaced) {
        std::uint64_t key = state.texture_psm | std::uint64_t{state.alpha_zero} << 8 | std::uint64_t{state.alpha_one} << 16 | std::uint64_t{state.black_transparent} << 24;
        key = mix(key, static_cast<std::uint64_t>(state.width_bits) | static_cast<std::uint64_t>(state.height_bits) << 8);
        const int levels = state.levels_far ? state.last_level + 1 : 1;
        std::uint64_t written = 0;
        for (int level = 0; level < levels; ++level) {
            key = mix(key, state.level_block[level] | std::uint64_t{state.level_width[level]} << 32);
            const GsPages pages = gs_pages(state.texture_psm, state.level_block[level], state.level_width[level], 0, std::max(1 << state.height_bits >> level, 1) - 1);
            for (std::uint32_t page = 0; page < std::min(pages.count, kPages); ++page) written = std::max(written, page_written[(pages.first + page) % kPages]);
        }
        if (indexed(state.texture_psm)) {
            const std::size_t entries = state.texture_psm == gs::kPsmt8 || state.texture_psm == gs::kPsmt8h ? 256 : 16;
            for (std::size_t entry = 0; entry < entries; entry += 2) key = mix(key, palette[entry] | std::uint64_t{palette[entry + 1]} << 32);
        }
        const auto [found, added] = textures.try_emplace(key, Texture{0, 0, 0, 0});
        Texture& texture = found->second;
        if (added || texture.written != written) {
            if (added) texture.number = ++last_number;
            texture.written = written;
            if (from_pack(gs, state, palette, texture, added)) {
                texture.used = lists;
                lowest_alpha = texture.lowest_alpha;
                replaced = true;
                return texture.number;
            }
            Command command;
            command.kind = Command::kTexture;
            command.number = texture.number;
            command.width = 1u << state.width_bits;
            command.height = 1u << state.height_bits;
            command.levels = static_cast<std::uint32_t>(levels);
            command.pixels = list->pixels.size();
            texture.lowest_alpha = 255;
            for (int level = 0; level < levels; ++level) {
                const std::size_t at = list->pixels.size(), size = std::size_t{std::max(command.width >> level, 1u)} * std::max(command.height >> level, 1u);
                list->pixels.resize(at + size);
                gs.read_texture(state, palette, level, &list->pixels[at]);
                for (std::size_t index = at; index < at + size; ++index) texture.lowest_alpha = std::min<std::uint8_t>(texture.lowest_alpha, list->pixels[index] >> 24);
            }
            list->commands.push_back(command);
        } else {
            send_replacement(texture);
        }
        texture.used = lists;
        lowest_alpha = texture.lowest_alpha;
        replaced = texture.replaced;
        return texture.number;
    }

    std::uint32_t palette_texture(const SoftwareGs::Palette& palette) {
        std::uint64_t key = 1;
        for (std::size_t entry = 0; entry < palette.size(); entry += 2) key = mix(key, palette[entry] | std::uint64_t{palette[entry + 1]} << 32);
        const auto [found, added] = textures.try_emplace(key, Texture{0, 0, 0, 0});
        found->second.used = lists;
        if (!added) return found->second.number;
        Command command;
        command.kind = Command::kTexture;
        command.number = found->second.number = ++last_number;
        command.width = 256;
        command.height = 1;
        command.pixels = list->pixels.size();
        list->pixels.insert(list->pixels.end(), palette.begin(), palette.end());
        list->commands.push_back(command);
        return command.number;
    }

    // Says whether blending can do it: the result is the source times something plus the frame times something from 0 to 1.
    static bool blending_does(const SoftwareGs::State& state) {
        if (!state.blended) return true;
        if (state.alpha_gate || state.alpha.c == 1) return false;
        const int of_source = (state.alpha.a == 0) - (state.alpha.b == 0), of_frame = (state.alpha.a == 1) - (state.alpha.b == 1);
        if (of_source < 0 && state.alpha.d != 0) return false;
        if (of_frame > 0 && state.alpha.d == 1) return false;
        return state.clamp_colour || (of_source == 0 && state.alpha.d == 1 && of_frame == 0);
    }

    // The source is added to or taken from a frame channel, all eight bits of it, and the sum wraps.
    static bool sums(const SoftwareGs::State& state) {
        const std::uint32_t mask = state.frame_mask;
        bool whole = (mask & 0xFF000000) == 0xFF000000;
        for (int channel = 0; channel < 3; ++channel) whole &= (mask >> (channel * 8) & 255) == 0 || (mask >> (channel * 8) & 255) == 255;
        return whole && state.blended && !state.clamp_colour && !state.alpha_gate && state.alpha.d == 1 && state.alpha.a != 1 && state.alpha.b != 1 && state.alpha.c != 1;
    }

    void draw(const SoftwareGs& gs, const SoftwareGs::State& state, const SoftwareGs::Palette* palette, const SoftwareGs::Primitive* primitives, std::size_t count) {
        int first_line = INT32_MAX, last_line = 0;
        for (std::size_t index = 0; index < count; ++index) {
            const SoftwareGs::Vertex* corner = primitives[index].vertices;
            const int bottom = (std::max({corner[0].y, corner[1].y, corner[2].y}) + 15) >> 4;
            const bool line = primitives[index].kind != gs::PrimKind::Sprite && primitives[index].kind != gs::PrimKind::Triangle;
            first_line = std::min(first_line, primitives[index].first_line);
            last_line = std::max(last_line, std::min(line ? bottom : bottom - 1, state.scissor_y1));  // no more: the next line may be another buffer's
        }
        if (first_line > last_line) return;
        const bool halves = narrow(state.frame_psm);
        if (halves) {  // two 16-bit lines have the memory of one 32-bit line
            first_line /= 2;
            last_line /= 2;
        }
        if (last_line >= static_cast<int>(kTargetLines)) {
            tell("a buffer has more lines than the picture is made for", state.frame_block, static_cast<std::uint32_t>(last_line));
            last_line = kTargetLines - 1;
        }
        const Buffer target = buffer(state.frame_block, state.frame_width, false);
        fill(gs, target, first_line, last_line);
        own(pages_of(target, first_line, last_line), target.number);

        Material material;
        material.target = target.number;
        material.scissor[0] = static_cast<std::uint32_t>(state.scissor_x0);
        material.scissor[1] = static_cast<std::uint32_t>(state.scissor_y0);
        material.scissor[2] = static_cast<std::uint32_t>(state.scissor_x1);
        material.scissor[3] = static_cast<std::uint32_t>(state.scissor_y1);
        const bool tests_depth = state.test.zte && state.test.ztst != gs::DepthTest::Always;
        if (tests_depth || state.depth_write) {
            material.depth = buffer(state.depth_block, state.frame_width, true).number;
            if (state.depth_write) own(gs_pages(state.depth_psm, state.depth_block, state.frame_width, first_line, last_line), kDepth);
            material.depth_test = state.test.zte ? state.test.ztst : gs::DepthTest::Always;
        }
        material.mask = state.frame_mask;
        material.fogged = state.fogged;
        material.fog_colour = state.fogged ? state.fog_colour : 0;
        material.blended = state.blended;
        if (state.blended) material.alpha = state.alpha;
        material.clamp_colour = state.clamp_colour;
        material.alpha_gate = state.alpha_gate;
        material.set_alpha_bit = state.set_alpha_bit;
        material.date = state.test.date;
        material.datm = state.test.datm;

        std::uint8_t lowest_alpha = 0;
        if (state.textured) {
            material.function = state.function;
            material.take_texture_alpha = state.take_texture_alpha;
            material.wrap_s = state.wrap_s;
            material.wrap_t = state.wrap_t;
            if (state.wrap_s >= 2) material.region[0] = state.minimum_u, material.region[1] = state.maximum_u;
            if (state.wrap_t >= 2) material.region[2] = state.minimum_v, material.region[3] = state.maximum_v;
            const std::uint32_t page = state.level_block[0] / 32 % kPages;
            const Buffer* source = owner[page] == kMemory || owner[page] == kDepth ? nullptr : buffer_at(owner[page]);
            if (owner[page] == kDepth) tell("a texture is read from a depth buffer", state.level_block[0], state.texture_psm);
            if (source != nullptr && (source->block != state.level_block[0] || source->width != state.level_width[0])) {
                tell("a texture lies inside a buffer", state.level_block[0], source->block);
                source = nullptr;
            }
            if (source != nullptr && indexed(state.texture_psm) && !in_alpha(state.texture_psm)) {
                tell("a buffer is read as indices", state.level_block[0], state.texture_psm);
                source = nullptr;
            }
            if (source != nullptr && narrow(state.texture_psm) != halves) {
                tell("a buffer is read in another size", state.level_block[0], state.texture_psm);
                source = nullptr;
            }
            if (source != nullptr) {
                fill(gs, *source, 0, std::min<int>(1 << state.height_bits, kTargetLines) - 1);
                source_of(state, palette, *source, primitives, count, material);
            } else {
                material.texels = Texels::kMemory;
                material.texture = texture(gs, state, *palette, lowest_alpha, material.replaced);
                material.texture_width = static_cast<float>(1 << state.width_bits);
                material.texture_height = static_cast<float>(1 << state.height_bits);
                material.linear_near = state.linear_near;
                material.linear_far = state.linear_far;
                if (!state.one_level) {
                    material.level_bias = state.level_bias;
                    material.level_scale = state.fixed_level ? 0.0f : static_cast<float>(1 << state.level_shift);
                    material.last_level = state.levels_far ? static_cast<float>(state.last_level) : 0.0f;
                }
            }
        }
        if (halves && material.texels != Texels::kHalves) {
            tell("a drawing into a 16-bit buffer is left out", state.frame_block, state.texture_psm);
            return;
        }

        bool whole_channels = true;
        for (int channel = 0; channel < 4; ++channel) whole_channels &= (state.frame_mask >> (channel * 8) & 255) == 0 || (state.frame_mask >> (channel * 8) & 255) == 255;
        if (halves) material.way = Way::kExact;
        else if (sums(state)) material.way = Way::kSum;
        else if (!whole_channels || !blending_does(state)) material.way = Way::kExact;
        const bool alpha_written = (state.frame_mask >> 24) != 0xFF;
        const bool reads = material.way == Way::kExact || (material.date && alpha_written);
        const bool apart = primitives[0].kind == gs::PrimKind::Sprite;  // the game's sprites tile
        material.one_by_one = reads && !apart && count > 1;

        const std::uint32_t first = static_cast<std::uint32_t>(list->vertices.size());
        if (halves) add_whole(state, first_line, last_line);
        else
            for (std::size_t index = 0; index < count; ++index) add(state, primitives[index]);
        const std::uint32_t vertices = static_cast<std::uint32_t>(list->vertices.size()) - first;
        if (vertices == 0) return;
        const auto put = [&](const Material& what) {
            if (add_depth(what, first, vertices, count == 1)) return;
            if (!list->commands.empty()) {
                Command& last = list->commands.back();
                if (last.kind == Command::kDraw && last.first + last.count == first && last.material == what && (!reads || what.one_by_one)) {
                    last.count += vertices;
                    return;
                }
            }
            Command command;
            command.material = what;
            command.first = first;
            command.count = vertices;
            list->commands.push_back(command);
        };

        // What fails the alpha test may still write the frame, the depth or the colour alone.
        gs::AlphaTest test = state.test.ate ? state.test.atst : gs::AlphaTest::Always;
        if (test == gs::AlphaTest::Gequal && always_passes(state, material, primitives, count, lowest_alpha)) test = gs::AlphaTest::Always;
        const auto failing = [&](Material what) {
            what.depth_write = state.depth_write && state.test.afail == gs::AlphaFail::ZbOnly;
            what.colour_write = state.test.afail != gs::AlphaFail::ZbOnly;
            if (state.test.afail == gs::AlphaFail::RgbOnly) what.mask |= 0xFF000000;
            return what;
        };
        if (test == gs::AlphaTest::Always) {
            material.depth_write = state.depth_write;
            put(material);
        } else if (test == gs::AlphaTest::Never) {
            if (state.test.afail != gs::AlphaFail::Keep) put(failing(material));
        } else {
            material.alpha_test = test;
            material.alpha_reference = state.test.aref;
            material.part = AlphaPart::kPassing;
            material.depth_write = state.depth_write;
            // The part that fails draws first when it leaves the depth alone: the other's depth would hide it.
            Material passing = material;
            material.part = AlphaPart::kFailing;
            if (state.test.afail != gs::AlphaFail::Keep) put(failing(material));
            put(passing);
        }
    }

    // The game draws its characters' outlines twice, line by line: the colour without the depth, then the depth alone. Both pass the same test
    // against the same depths, so the first of them can write both. Says whether these vertices were such a depth, which are then dropped.
    bool add_depth(const Material& what, std::uint32_t first, std::uint32_t count, bool one) {
        if (what.colour_write || !what.depth_write || what.alpha_test != gs::AlphaTest::Always || list->commands.empty()) return false;
        Command& last = list->commands.back();
        if (last.kind != Command::kDraw || last.count != count || last.first + count != first) return false;
        const Material& before = last.material;
        if (!before.colour_write || before.depth_write || before.alpha_test != gs::AlphaTest::Always || before.date || what.date || before.way != Way::kBlend || before.target != what.target ||
            before.depth != what.depth || before.depth_test != what.depth_test || !std::equal(before.scissor, before.scissor + 4, what.scissor))
            return false;
        if (!one && before.depth_test != gs::DepthTest::Always) return false;  // one's depth would hide the next one's colour
        for (std::uint32_t index = 0; index < count; ++index) {
            const GpuVertex &a = list->vertices[last.first + index], &b = list->vertices[first + index];
            if (a.x != b.x || a.y != b.y || a.z != b.z) return false;
        }
        list->vertices.resize(first);
        last.material.depth_write = true;
        if (list->commands.size() > 1) {
            Command& earlier = list->commands[list->commands.size() - 2];
            if (earlier.kind == Command::kDraw && earlier.first + earlier.count == last.first && earlier.material == last.material) {
                earlier.count += count;
                list->commands.pop_back();
            }
        }
        return true;
    }

    static bool always_passes(const SoftwareGs::State& state, const Material& material, const SoftwareGs::Primitive* primitives, std::size_t count, std::uint8_t lowest_alpha) {
        int lowest = 255;
        for (std::size_t index = 0; index < count; ++index)
            for (const SoftwareGs::Vertex& vertex : primitives[index].vertices) lowest = std::min<int>(lowest, vertex.rgba[3]);
        if (state.textured && state.take_texture_alpha) {
            if (material.texels != Texels::kMemory) return false;
            lowest = state.function == gs::Tfx::Modulate ? lowest * lowest_alpha >> 7 : state.function == gs::Tfx::Highlight ? lowest + lowest_alpha : lowest_alpha;
        }
        return lowest >= state.test.aref;
    }

    // A texture that is a frame buffer.
    void source_of(const SoftwareGs::State& state, const SoftwareGs::Palette* palette, const Buffer& source, const SoftwareGs::Primitive* primitives, std::size_t count, Material& material) {
        material.source = source.number;
        material.texture_width = static_cast<float>(source.width * 64);
        material.texture_height = static_cast<float>(source.lines);
        material.linear_near = material.linear_far = state.linear_near && !indexed(state.texture_psm);
        if (indexed(state.texture_psm)) material.palette = palette_texture(*palette);
        const SoftwareGs::Vertex &a = primitives[0].vertices[0], &b = primitives[0].vertices[1];
        const bool sprites = primitives[0].kind == gs::PrimKind::Sprite && state.texel_coordinates;
        if (narrow(state.texture_psm)) {
            const int x = (std::min(a.x, b.x) + 15) >> 4, y = (std::min(a.y, b.y) + 15) >> 4;
            const int u = (a.x < b.x ? a.u : b.u) >> 4, v = (a.y < b.y ? a.v : b.v) >> 4;
            const std::uint32_t to = gs_pixel_index(state.frame_psm, 0, state.frame_width, x, y), from = gs_pixel_index(state.texture_psm, 0, state.level_width[0], u, v);
            if (!sprites || to >> 1 != from >> 1) tell("16-bit pixels are moved to other places", to, from);
            if (state.alpha_zero >= 128 || state.alpha_one < 128 || state.black_transparent) tell("16-bit pixels are moved with another top bit", state.alpha_zero, state.alpha_one);
            material.texels = Texels::kHalves;
            material.to_high = (to & 1) != 0;
            material.from_high = (from & 1) != 0;
            const std::uint32_t mask = ~state.frame_mask;
            material.half_mask = (mask >> 3 & 0x1F) | (mask >> 6 & 0x3E0) | (mask >> 9 & 0x7C00) | (mask >> 16 & 0x8000);
            return;
        }
        // The same size on the screen as in the buffer: pixels are taken as they are, which the half texel the game adds would shift at a higher resolution.
        bool same = sprites;
        const int offset_x = (a.u >> 4) - ((a.x + 15) >> 4), offset_y = (a.v >> 4) - ((a.y + 15) >> 4);
        for (std::size_t index = 0; index < count && same; ++index) {
            const SoftwareGs::Vertex &from = primitives[index].vertices[0], &to = primitives[index].vertices[1];
            same = std::abs((to.u - from.u) - (to.x - from.x)) <= 16 && std::abs((to.v - from.v) - (to.y - from.y)) <= 16 && (from.u >> 4) - ((from.x + 15) >> 4) == offset_x &&
                   (from.v >> 4) - ((from.y + 15) >> 4) == offset_y &&
                   (!state.linear_near || ((from.u - from.x) & 15) == 8) && (!state.linear_near || ((from.v - from.y) & 15) == 8);  // filtered: at a texel's middle
        }
        if (source.number == material.target && !same) tell("a buffer is drawn into itself at another place", source.block, state.texture_psm);
        material.texels = same ? Texels::kSamePixel : Texels::kBuffer;
        if (same) {
            material.offset_x = offset_x;
            material.offset_y = offset_y;
            material.linear_near = material.linear_far = false;
        }
    }

    GpuVertex convert(const SoftwareGs::State& state, const SoftwareGs::Vertex& vertex, const SoftwareGs::Vertex& colour) const {
        GpuVertex result;
        result.x = static_cast<float>(vertex.x) / 16.0f;
        result.y = static_cast<float>(vertex.y) / 16.0f;
        const bool narrow_depth = narrow(state.depth_psm);  // the game's 32-bit depths use 24 bits
        result.z = static_cast<float>(static_cast<double>(std::min(vertex.z, narrow_depth ? 0xFFFFu : 0xFFFFFFu)) / (narrow_depth ? 65536.0 : 16777216.0));
        std::memcpy(result.rgba, colour.rgba, 4);
        if (!state.textured) {
            result.s = result.t = 0;
            result.q = 1;
        } else if (state.texel_coordinates) {
            result.s = static_cast<float>(vertex.u) / 16.0f;
            result.t = static_cast<float>(vertex.v) / 16.0f;
            result.q = 1;
        } else {
            result.s = vertex.s * static_cast<float>(1 << state.width_bits);
            result.t = vertex.t * static_cast<float>(1 << state.height_bits);
            result.q = vertex.q;
        }
        result.fog = vertex.fog;
        return result;
    }

    void quad(const GpuVertex (&corner)[4]) {
        for (const int index : {0, 1, 2, 2, 1, 3}) list->vertices.push_back(corner[index]);
    }

    void add(const SoftwareGs::State& state, const SoftwareGs::Primitive& primitive) {
        const SoftwareGs::Vertex &a = primitive.vertices[0], &b = primitive.vertices[1], &c = primitive.vertices[2];
        if (primitive.kind == gs::PrimKind::Triangle) {
            for (const SoftwareGs::Vertex* vertex : {&a, &b, &c}) list->vertices.push_back(convert(state, *vertex, state.smooth ? *vertex : c));
            return;
        }
        if (primitive.kind == gs::PrimKind::Sprite) {
            GpuVertex first = convert(state, a, b), second = convert(state, b, b);
            first.z = second.z;
            first.fog = second.fog;
            if (!state.texel_coordinates && state.textured) {  // the second corner's q is the sprite's
                first.q = second.q = second.q != 0 ? second.q : 1;
            }
            GpuVertex corner[4] = {first, first, first, second};
            corner[1].x = second.x, corner[1].s = second.s;
            corner[2].y = second.y, corner[2].t = second.t;
            quad(corner);
            return;
        }
        // a line is one pixel wide across the direction it goes in
        GpuVertex from = convert(state, a, state.smooth ? a : b), to = convert(state, b, b);
        const bool point = primitive.kind == gs::PrimKind::Point, flat = std::abs(b.x - a.x) >= std::abs(b.y - a.y);
        GpuVertex corner[4] = {from, from, to, to};
        if (point) {
            for (int index = 0; index < 4; ++index) {
                corner[index].x += (index & 1) != 0 ? 0.5f : -0.5f;
                corner[index].y += (index & 2) != 0 ? 0.5f : -0.5f;
            }
        } else {
            for (int index = 0; index < 4; ++index) (flat ? corner[index].y : corner[index].x) += (index & 1) != 0 ? 0.5f : -0.5f;
        }
        quad(corner);
    }

    // One quadrangle for the sprites that move halves of pixels, which go over the whole buffer.
    void add_whole(const SoftwareGs::State& state, int first_line, int last_line) {
        GpuVertex corner[4] = {};
        for (int index = 0; index < 4; ++index) {
            corner[index].x = (index & 1) != 0 ? static_cast<float>(state.frame_width * 64) : 0.0f;
            corner[index].y = static_cast<float>((index & 2) != 0 ? last_line + 1 : first_line);
            corner[index].q = 1;
        }
        quad(corner);
    }

    void end_list() {
        ++lists;
        replacement_bytes = 0;
        for (auto at = textures.begin(); at != textures.end();) {
            if (at->second.used + kKeptLists >= lists) {
                ++at;
                continue;
            }
            Command command;
            command.kind = Command::kDeleteTexture;
            command.number = at->second.number;
            list->commands.push_back(command);
            at = textures.erase(at);
        }
    }
};

GpuGs::GpuGs() : m_shared(std::make_unique<Shared>()), m_recorder(std::make_unique<Recorder>()) {}

void GpuGs::draw(const SoftwareGs& gs, const std::vector<SoftwareGs::State>& states, const std::vector<SoftwareGs::Palette>& palettes,
                 const std::vector<SoftwareGs::Primitive>& primitives) {
    static const SoftwareGs::Palette kNoPalette{};
    for (std::size_t first = 0; first < primitives.size();) {
        std::size_t end = first + 1;
        // a draw is of one kind of primitive
        while (end < primitives.size() && primitives[end].state == primitives[first].state && primitives[end].kind == primitives[first].kind) ++end;
        const SoftwareGs::State& state = states[primitives[first].state];
        m_recorder->draw(gs, state, state.palette < palettes.size() ? &palettes[state.palette] : &kNoPalette, &primitives[first], end - first);
        first = end;
    }
}

void GpuGs::written(GsPages pages) {
    ++m_recorder->writes;
    for (std::uint32_t page = 0; page < std::min(pages.count, kPages); ++page) {
        const std::uint32_t at = (pages.first + page) % kPages;
        m_recorder->page_written[at] = m_recorder->writes;
        m_recorder->owner[at] = kMemory;
    }
}

void GpuGs::show(const SoftwareGs& gs, std::uint32_t block, std::uint32_t buffer_width, std::uint8_t, int x, int y, int width, int height) {
    Recorder& recorder = *m_recorder;
    const Recorder::Buffer buffer = recorder.buffer(block, buffer_width, false);
    recorder.fill(gs, buffer, y, y + height - 1);
    Command command;
    command.kind = Command::kShow;
    command.number = buffer.number;
    command.x = x;
    command.y = y;
    command.width = static_cast<std::uint32_t>(width);
    command.height = static_cast<std::uint32_t>(height);
    recorder.list->commands.push_back(command);
    recorder.end_list();
    std::unique_lock<std::mutex> lock(m_shared->mutex);
    m_shared->taken.wait_for(lock, std::chrono::milliseconds(500), [this] { return m_shared->ready.size() < 3; });
    m_shared->ready.push_back(std::move(recorder.list));
    if (m_shared->empty.empty()) {
        recorder.list = std::make_unique<List>();
    } else {
        recorder.list = std::move(m_shared->empty.back());
        m_shared->empty.pop_back();
    }
}

// ---- the context's side

namespace {

using namespace openrac::gl;
constexpr GLenum kSourceOneColour = 0x88F9, kNearestMipmapNearest = 0x2700, kLinearMipmapNearest = 0x2701, kDepthClamp = 0x864F;

constexpr const char* kVertexShader = R"(#version 410 core
layout(location = 0) in vec3 aPosition;
layout(location = 1) in vec4 aColour;
layout(location = 2) in vec3 aTexture;
layout(location = 3) in float aFog;
uniform vec4 uTarget;  // width and height in console pixels, the scale
noperspective out vec4 vColour;
noperspective out vec3 vTexture;
noperspective out float vFog;
void main() {
    // The chip draws a pixel when its corner is inside; OpenGL looks at the pixel's middle. On an edge, the left ones belong to the triangle and
    // then the ones on top: a shift to the left, and a much smaller one up, has the same effect.
    vec2 at = (aPosition.xy * uTarget.z + 0.5 - vec2(1.0 / 32.0, 1.0 / 256.0)) / (uTarget.xy * uTarget.z);
    gl_Position = vec4(at * 2.0 - 1.0, aPosition.z * 2.0 - 1.0, 1.0);
    vColour = aColour;
    vTexture = aTexture;
    vFog = aFog;
}
)";

// TEXELS, WAY, DATE and TEST are defined in front of it. Colours are whole numbers from 0 to 255, as the chip computes.
constexpr const char* kFragmentShader = R"(
noperspective in vec4 vColour;
noperspective in vec3 vTexture;
noperspective in float vFog;
layout(location = 0, index = 0) out vec4 oColour;
#if WAY == 0
layout(location = 0, index = 1) out vec4 oFactor;
#endif
uniform vec4 uTarget;
uniform sampler2D uTexture;   // the texture, or the buffer the texels come from
uniform sampler2D uFrame;     // the buffer that is drawn into
uniform sampler2D uPalette;
uniform vec4 uSize;           // of the texture; whether there is a palette; whether its alpha is used
uniform vec4 uLevel;          // bias, scale, last level
uniform vec4 uWrap;           // the modes; the offset of the pixel that is read
uniform vec4 uRegion;
uniform vec4 uFunction;       // the texture function, fog, the alpha test, its reference
uniform vec4 uFogColour;
uniform vec4 uBlend;          // a, b, c, d
uniform vec4 uFixed;          // the fixed factor, whether there is blending, whether the result is clamped, the bit set in alpha
uniform vec4 uGate;           // PABE, DATM, from the high half, to the high half
uniform vec4 uMask;           // the bits that are kept, a byte for each channel; of a half: its bits that are written

vec4 bytes(vec4 value) { return floor(value * 255.0 + 0.5); }

float wrapped(float at, float mode, float low, float high, float size) {
    if (mode == 2.0) return clamp(at, low + 0.5, high + 0.5);
    if (mode == 3.0) return float((int(floor(at)) & int(low)) | int(high)) + 0.5;
    return at;
}

vec4 texel() {
#if TEXELS == 3
    vec4 colour = bytes(texelFetch(uTexture, ivec2(gl_FragCoord.xy) + ivec2(uWrap.zw * uTarget.z), 0));
#else
    vec3 here = vTexture - dFdx(vTexture) / 32.0 - dFdy(vTexture) / 256.0;
    vec2 at = here.xy / here.z;
    float level = 0.0;
#if TEXELS == 1
    if (uLevel.z > 0.0) level = clamp(floor(uLevel.x - log2(abs(vTexture.z)) * uLevel.y + 0.5), 0.0, uLevel.z);
#endif
    at.x = wrapped(at.x, uWrap.x, uRegion.x, uRegion.y, uSize.x);
    at.y = wrapped(at.y, uWrap.y, uRegion.z, uRegion.w, uSize.y);
    vec4 colour;
    if (uLevel.w != 0.0) {
        vec2 plain = vTexture.xy / vTexture.z;
        colour = bytes(textureGrad(uTexture, at / uSize.xy, dFdx(plain) / uSize.xy, dFdy(plain) / uSize.xy));
    } else {
        colour = bytes(textureLod(uTexture, at / uSize.xy, level));
    }
#endif
    if (uSize.z != 0.0) colour = bytes(texelFetch(uPalette, ivec2(int(colour.a), 0), 0));
    return colour;
}

int low_half(vec4 pixel) { return int(pixel.r) | int(pixel.g) << 8; }
int high_half(vec4 pixel) { return int(pixel.b) | int(pixel.a) << 8; }

void main() {
#if WAY == 1 || DATE == 1
    vec4 frame = bytes(texelFetch(uFrame, ivec2(gl_FragCoord.xy), 0));
#endif
#if TEXELS == 4
    vec4 other = bytes(texelFetch(uTexture, ivec2(gl_FragCoord.xy), 0));
    int from = uGate.z != 0.0 ? high_half(other) : low_half(other);
    int to = uGate.w != 0.0 ? high_half(frame) : low_half(frame);
    int written = int(uMask.x) | int(uMask.y) << 8;
    int result = (to & ~written) | (from & written);
    vec2 pair = vec2(float(result & 255), float(result >> 8));
    oColour = (uGate.w != 0.0 ? vec4(frame.rg, pair) : vec4(pair, frame.ba)) / 255.0;
#else
    // the values at the pixel's corner: see the vertices
    vec4 colour = floor(clamp(vColour - dFdx(vColour) / 32.0 - dFdy(vColour) / 256.0, 0.0, 255.0) + 0.002);
#if TEXELS != 0
    vec4 texture_colour = texel();
    float vertex_alpha = colour.a;
    if (uFunction.x == 1.0) colour.rgb = texture_colour.rgb;
    else colour.rgb = min(floor(colour.rgb * texture_colour.rgb / 128.0) + (uFunction.x == 0.0 ? 0.0 : vertex_alpha), 255.0);
    if (uSize.w != 0.0) {
        if (uFunction.x == 0.0) colour.a = min(floor(vertex_alpha * texture_colour.a / 128.0), 255.0);
        else if (uFunction.x == 2.0) colour.a = min(vertex_alpha + texture_colour.a, 255.0);
        else colour.a = texture_colour.a;
    }
#endif
    if (uFunction.y != 0.0) {
        float fog = floor(clamp(vFog, 0.0, 255.0) + 0.002);
        colour.rgb = floor((fog * colour.rgb + (255.0 - fog) * uFogColour.rgb + 128.0) / 256.0);
    }
#if TEST != 0
    float test = uFunction.z, reference = uFunction.w;
    bool passes = test == 2.0 ? colour.a < reference : test == 3.0 ? colour.a <= reference : test == 4.0 ? colour.a == reference :
                  test == 5.0 ? colour.a >= reference : test == 6.0 ? colour.a > reference : colour.a != reference;
    if (passes != (TEST == 1)) discard;
#endif
#if DATE == 1
    if ((frame.a >= 128.0) != (uGate.y != 0.0)) discard;
#endif
    float alpha = colour.a >= 128.0 ? colour.a : colour.a + uFixed.w;
#if WAY == 0
    vec3 factor = vec3(0.0);
    if (uFixed.y != 0.0) {
        float share = (uBlend.z == 0.0 ? colour.a : uFixed.x) / 128.0;
        float of_source = (uBlend.x == 0.0 ? share : 0.0) - (uBlend.y == 0.0 ? share : 0.0) + (uBlend.w == 0.0 ? 1.0 : 0.0);
        float of_frame = (uBlend.x == 1.0 ? share : 0.0) - (uBlend.y == 1.0 ? share : 0.0) + (uBlend.w == 1.0 ? 1.0 : 0.0);
        colour.rgb *= max(of_source, 0.0);
        factor = vec3(clamp(of_frame, 0.0, 1.0));
    }
    oColour = vec4(colour.rgb, alpha) / 255.0;
    oFactor = vec4(factor, 0.0);
#elif WAY == 1
    if (uFixed.y != 0.0 && !(uGate.x != 0.0 && colour.a < 128.0)) {
        float share = uBlend.z == 0.0 ? colour.a : uBlend.z == 1.0 ? frame.a : uFixed.x;
        vec3 first = uBlend.x == 0.0 ? colour.rgb : uBlend.x == 1.0 ? frame.rgb : vec3(0.0);
        vec3 second = uBlend.y == 0.0 ? colour.rgb : uBlend.y == 1.0 ? frame.rgb : vec3(0.0);
        vec3 third = uBlend.w == 0.0 ? colour.rgb : uBlend.w == 1.0 ? frame.rgb : vec3(0.0);
        colour.rgb = floor((first - second) * share / 128.0) + third;
        colour.rgb = uFixed.z != 0.0 ? clamp(colour.rgb, 0.0, 255.0) : mod(colour.rgb, 256.0);
    }
    ivec4 kept = ivec4(uMask);
    oColour = vec4((ivec4(colour.rgb, alpha) & ~kept) | (ivec4(frame) & kept)) / 255.0;
#else
    float share = uBlend.z == 0.0 ? colour.a : uFixed.x;
    vec3 first = uBlend.x == 0.0 ? colour.rgb : vec3(0.0), second = uBlend.y == 0.0 ? colour.rgb : vec3(0.0);
    oColour = vec4(floor((first - second) * share / 128.0), 0.0);
#endif
#endif
}
)";

// Adds up what kSum has gathered.
constexpr const char* kSumShader = R"(#version 410 core
layout(location = 0) out vec4 oColour;
uniform sampler2D uTexture;  // the sums
uniform sampler2D uFrame;
void main() {
    vec4 frame = floor(texelFetch(uFrame, ivec2(gl_FragCoord.xy), 0) * 255.0 + 0.5);
    vec4 sum = floor(texelFetch(uTexture, ivec2(gl_FragCoord.xy), 0) + 0.5);
    oColour = mod(frame + sum, 256.0) / 255.0;
}
)";
constexpr const char* kWholeShader = R"(#version 410 core
void main() { gl_Position = vec4(vec2(gl_VertexID & 1, gl_VertexID >> 1) * 4.0 - 1.0, 0.0, 1.0); }
)";

}  // namespace

struct GpuGs::Player {
    struct Image {
        GLuint texture = 0, framebuffer = 0;
        std::uint32_t width = 0, height = 0, levels = 1;
        bool depth = false;
    };
    struct Program {
        GLuint name = 0;
        GLint target, texture, frame, palette, size, level, wrap, region, function, fog_colour, blend, fixed, gate, mask;
    };

    int scale = 1;
    const bool tracing = std::getenv("SLY2_TRACE_GPU") != nullptr;  // what each list is made of
    void(OPENRAC_GLAPI* barrier)() = nullptr;
    std::unordered_map<std::uint32_t, Image> images;  // buffers and textures
    std::map<std::pair<std::uint32_t, std::uint32_t>, GLuint> framebuffers;
    std::map<std::uint32_t, Program> programs;
    std::map<std::uint32_t, GLuint> samplers;
    GLuint vertex_shader = 0, vertices = 0, array = 0, empty_array = 0, sum_program = 0;
    GLuint picture = 0, picture_framebuffer = 0;  // a copy of what is shown, which the next list may draw over
    std::uint32_t picture_width = 0, picture_height = 0;
    Image sums, copy, filler;
    std::uint32_t summed = 0;  // the buffer the sums are for
    std::uint32_t sum_mask = 0;

    std::uint64_t barriers = 0;
    std::uint32_t settled = 0;  // the buffer that nothing was drawn into since it was made readable
    const Material* bound = nullptr;
    Material last;

    static GLuint compile(GLenum kind, const std::string& source, std::string& error) {
        const GLuint shader = glCreateShader(kind);
        const char* text = source.c_str();
        glShaderSource(shader, 1, &text, nullptr);
        glCompileShader(shader);
        GLint good = 0;
        glGetShaderiv(shader, GL_COMPILE_STATUS, &good);
        if (good == 0) {
            char log[2000] = "";
            glGetShaderInfoLog(shader, sizeof log, nullptr, log);
            error = log;
        }
        return shader;
    }

    static GLuint link(GLuint vertex, GLuint fragment, std::string& error) {
        const GLuint program = glCreateProgram();
        glAttachShader(program, vertex);
        glAttachShader(program, fragment);
        glLinkProgram(program);
        GLint good = 0;
        glGetProgramiv(program, GL_LINK_STATUS, &good);
        if (good == 0) {
            char log[2000] = "";
            glGetProgramInfoLog(program, sizeof log, nullptr, log);
            error += log;
        }
        return program;
    }

    bool open(GetProcedure get, int times, std::string& error) {
        scale = times;
        if (has_extension("GL_ARB_texture_barrier")) barrier = reinterpret_cast<decltype(barrier)>(get("glTextureBarrier"));
        if (barrier == nullptr && has_extension("GL_NV_texture_barrier")) barrier = reinterpret_cast<decltype(barrier)>(get("glTextureBarrierNV"));
        if (std::getenv("SLY2_NO_TEXTURE_BARRIER") != nullptr) barrier = nullptr;
        vertex_shader = compile(GL_VERTEX_SHADER, kVertexShader, error);
        const GLuint whole = compile(GL_VERTEX_SHADER, kWholeShader, error), sum = compile(GL_FRAGMENT_SHADER, kSumShader, error);
        sum_program = link(whole, sum, error);
        glDeleteShader(whole);
        glDeleteShader(sum);
        if (!error.empty()) return false;
        glUseProgram(sum_program);
        glUniform1i(glGetUniformLocation(sum_program, "uTexture"), 0);
        glUniform1i(glGetUniformLocation(sum_program, "uFrame"), 1);
        glGenBuffers(1, &vertices);
        glGenVertexArrays(1, &array);
        glGenVertexArrays(1, &empty_array);
        glBindVertexArray(array);
        glBindBuffer(GL_ARRAY_BUFFER, vertices);
        const auto attribute = [](GLuint index, GLint size, GLenum type, std::size_t offset) {
            glEnableVertexAttribArray(index);
            glVertexAttribPointer(index, size, type, GL_FALSE, sizeof(GpuVertex), reinterpret_cast<const void*>(offset));
        };
        attribute(0, 3, GL_FLOAT, offsetof(GpuVertex, x));
        attribute(1, 4, GL_UNSIGNED_BYTE, offsetof(GpuVertex, rgba));
        attribute(2, 3, GL_FLOAT, offsetof(GpuVertex, s));
        attribute(3, 1, GL_FLOAT, offsetof(GpuVertex, fog));
        glBindVertexArray(0);
        return true;
    }

    const Program& program(const Material& material) {
        const std::uint32_t test = material.alpha_test == gs::AlphaTest::Always ? 0 : material.part == AlphaPart::kPassing ? 1 : 2;
        const std::uint32_t key = static_cast<std::uint32_t>(material.texels) | static_cast<std::uint32_t>(material.way) << 4 | (material.date ? 1u : 0u) << 8 | test << 12;
        const auto [found, added] = programs.try_emplace(key);
        Program& result = found->second;
        if (!added) return result;
        const auto define = [](const char* name, std::uint32_t value) { return "#define " + std::string(name) + " " + std::to_string(value) + "\n"; };
        std::string error;
        const GLuint fragment = compile(GL_FRAGMENT_SHADER,
                                        "#version 410 core\n" + define("TEXELS", static_cast<std::uint32_t>(material.texels)) + define("WAY", static_cast<std::uint32_t>(material.way)) +
                                            define("DATE", material.date ? 1 : 0) + define("TEST", test) + kFragmentShader,
                                        error);
        result.name = link(vertex_shader, fragment, error);
        glDeleteShader(fragment);
        if (!error.empty()) std::fprintf(stderr, "GPU GS: a shader does not compile: %s\n", error.c_str());
        const auto place = [&](const char* name) { return glGetUniformLocation(result.name, name); };
        result.target = place("uTarget"), result.size = place("uSize"), result.level = place("uLevel"), result.wrap = place("uWrap"), result.region = place("uRegion");
        result.function = place("uFunction"), result.fog_colour = place("uFogColour"), result.blend = place("uBlend"), result.fixed = place("uFixed");
        result.gate = place("uGate"), result.mask = place("uMask");
        glUseProgram(result.name);
        glUniform1i(place("uTexture"), 0);
        glUniform1i(place("uFrame"), 1);
        glUniform1i(place("uPalette"), 2);
        return result;
    }

    // Repeat or clamp in each direction, and the filters near and far.
    GLuint sampler(const Material& material) {
        const bool clamp_s = material.wrap_s != 0 || material.texels != Texels::kMemory, clamp_t = material.wrap_t != 0 || material.texels != Texels::kMemory;
        const std::uint32_t key = (clamp_s ? 1 : 0) | (clamp_t ? 2 : 0) | (material.linear_near ? 4 : 0) | (material.linear_far ? 8 : 0) | (material.replaced ? 16 : 0);
        const auto [found, added] = samplers.try_emplace(key, 0);
        if (added) {
            glGenSamplers(1, &found->second);
            glSamplerParameteri(found->second, GL_TEXTURE_WRAP_S, clamp_s ? GL_CLAMP_TO_EDGE : GL_REPEAT);
            glSamplerParameteri(found->second, GL_TEXTURE_WRAP_T, clamp_t ? GL_CLAMP_TO_EDGE : GL_REPEAT);
            glSamplerParameteri(found->second, GL_TEXTURE_MAG_FILTER, material.linear_near || material.replaced ? GL_LINEAR : GL_NEAREST);
            glSamplerParameteri(found->second, GL_TEXTURE_MIN_FILTER, material.replaced ? GL_LINEAR_MIPMAP_LINEAR : material.linear_far ? kLinearMipmapNearest : kNearestMipmapNearest);
        }
        return found->second;
    }

    void make(Image& image, GLint format, std::uint32_t width, std::uint32_t height, GLenum layout, GLenum type) {
        if (image.texture == 0) glGenTextures(1, &image.texture);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, image.texture);
        glTexImage2D(GL_TEXTURE_2D, 0, format, static_cast<GLsizei>(width), static_cast<GLsizei>(height), 0, layout, type, nullptr);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL, 0);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        image.width = width;
        image.height = height;
    }

    GLuint framebuffer(std::uint32_t colour, std::uint32_t depth) {
        const auto [found, added] = framebuffers.try_emplace({colour, depth}, 0);
        if (added) {
            glGenFramebuffers(1, &found->second);
            glBindFramebuffer(GL_FRAMEBUFFER, found->second);
            if (colour != 0) glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, images[colour].texture, 0);
            if (depth != 0) glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, images[depth].texture, 0);
            if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) std::fprintf(stderr, "GPU GS: a frame buffer is not complete\n");
        }
        return found->second;
    }

    void make_buffer(const Command& command) {
        Image& image = images[command.number];
        image.depth = command.depth_buffer;
        const std::uint32_t times = static_cast<std::uint32_t>(scale);
        if (command.depth_buffer) make(image, GL_DEPTH_COMPONENT32F, command.width * times, command.height * times, GL_DEPTH_COMPONENT, GL_FLOAT);
        else make(image, GL_RGBA8, command.width * times, command.height * times, GL_RGBA, GL_UNSIGNED_BYTE);
        glBindFramebuffer(GL_FRAMEBUFFER, command.depth_buffer ? framebuffer(0, command.number) : framebuffer(command.number, 0));
        glDisable(GL_SCISSOR_TEST);
        glDepthMask(1);
        glColorMask(1, 1, 1, 1);
        glClearColor(0, 0, 0, 0);
        glClearDepth(0);
        glClear(command.depth_buffer ? GL_DEPTH_BUFFER_BIT : GL_COLOR_BUFFER_BIT);
        bound = nullptr;
    }

    void make_texture(const Command& command, const List& list) {
        Image& image = images[command.number];
        if (image.texture == 0) glGenTextures(1, &image.texture);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, image.texture);
        glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
        const std::uint32_t* pixels = &list.pixels[command.pixels];
        const bool same = image.width == command.width && image.height == command.height && image.levels == command.levels;
        const bool generate = command.levels == 0;
        for (std::uint32_t level = 0; level < (generate ? 1 : command.levels); ++level) {
            const GLsizei width = static_cast<GLsizei>(std::max(command.width >> level, 1u)), height = static_cast<GLsizei>(std::max(command.height >> level, 1u));
            if (same) glTexSubImage2D(GL_TEXTURE_2D, static_cast<GLint>(level), 0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
            else glTexImage2D(GL_TEXTURE_2D, static_cast<GLint>(level), GL_RGBA8, width, height, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
            pixels += static_cast<std::size_t>(width) * static_cast<std::size_t>(height);
        }
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAX_LEVEL, generate ? 1000 : static_cast<GLint>(command.levels) - 1);
        if (generate) glGenerateMipmap(GL_TEXTURE_2D);
        image.width = command.width;
        image.height = command.height;
        image.levels = command.levels;
        bound = nullptr;
    }

    void fill(const Command& command, const List& list) {
        if (filler.texture == 0 || filler.width != command.width || filler.height != command.height) {
            make(filler, GL_RGBA8, command.width, command.height, GL_RGBA, GL_UNSIGNED_BYTE);
            if (filler.framebuffer == 0) glGenFramebuffers(1, &filler.framebuffer);
            glBindFramebuffer(GL_FRAMEBUFFER, filler.framebuffer);
            glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, filler.texture, 0);
        }
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, filler.texture);
        glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, static_cast<GLsizei>(command.width), static_cast<GLsizei>(command.height), GL_RGBA, GL_UNSIGNED_BYTE, &list.pixels[command.pixels]);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, filler.framebuffer);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, framebuffer(command.number, 0));
        glBindFramebuffer(GL_READ_FRAMEBUFFER, filler.framebuffer);
        glDisable(GL_SCISSOR_TEST);
        glColorMask(1, 1, 1, 1);
        const GLint width = static_cast<GLint>(command.width), height = static_cast<GLint>(command.height);
        settled = 0;
        glBlitFramebuffer(0, 0, width, height, command.x * scale, command.y * scale, (command.x + width) * scale, (command.y + height) * scale, GL_COLOR_BUFFER_BIT, GL_NEAREST);
        bound = nullptr;
    }

    // The buffer as it is now can be read by what is drawn next. Without the extension that is a copy of it.
    GLuint readable(std::uint32_t number) {
        const Image& image = images[number];
        if (std::exchange(settled, number) == number) return barrier != nullptr ? image.texture : copy.texture;
        ++barriers;
        if (barrier != nullptr) {
            barrier();
            return image.texture;
        }
        if (copy.width != image.width || copy.height != image.height) make(copy, GL_RGBA8, image.width, image.height, GL_RGBA, GL_UNSIGNED_BYTE);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, framebuffer(number, 0));
        glActiveTexture(GL_TEXTURE0 + 3);
        glBindTexture(GL_TEXTURE_2D, copy.texture);
        glCopyTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 0, 0, static_cast<GLsizei>(image.width), static_cast<GLsizei>(image.height));
        return copy.texture;
    }

    void bind(GLenum unit, GLuint texture, GLuint sampler_name) {
        glActiveTexture(GL_TEXTURE0 + unit);
        glBindTexture(GL_TEXTURE_2D, texture);
        glBindSampler(unit, sampler_name);
    }

    static void colour_mask(std::uint32_t mask) {
        glColorMask((mask & 0xFF) == 0, (mask & 0xFF00) == 0, (mask & 0xFF0000) == 0, (mask & 0xFF000000) == 0);
    }

    // Before a run of sums: a buffer of floating-point numbers at 0, with the frame's depth.
    void begin_sums(const Material& material) {
        const Image& image = images[material.target];
        if (sums.width != image.width || sums.height != image.height) {
            make(sums, GL_RGBA16F, image.width, image.height, GL_RGBA, GL_HALF_FLOAT);
            if (sums.framebuffer == 0) glGenFramebuffers(1, &sums.framebuffer);
        }
        glBindFramebuffer(GL_FRAMEBUFFER, sums.framebuffer);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, sums.texture, 0);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, material.depth != 0 ? images[material.depth].texture : 0, 0);
        glDisable(GL_SCISSOR_TEST);
        glColorMask(1, 1, 1, 1);
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
        summed = material.target;
        sum_mask = material.mask;
        bound = nullptr;
    }

    void end_sums() {
        if (summed == 0) return;
        const std::uint32_t number = std::exchange(summed, 0);
        glBindFramebuffer(GL_FRAMEBUFFER, framebuffer(number, 0));
        const GLuint frame = readable(number);
        glUseProgram(sum_program);
        bind(0, sums.texture, 0);
        bind(1, frame, 0);
        glDisable(GL_SCISSOR_TEST);
        glDisable(GL_DEPTH_TEST);
        glDisable(GL_BLEND);
        colour_mask(sum_mask);
        glViewport(0, 0, static_cast<GLsizei>(images[number].width), static_cast<GLsizei>(images[number].height));
        glBindVertexArray(empty_array);
        glDrawArrays(GL_TRIANGLES, 0, 3);
        settled = 0;
        glBindVertexArray(array);
        bound = nullptr;
    }

    // How many vertices from `first` on can be drawn at once when each triangle has to see what the ones before it drew: until one covers another.
    static std::uint32_t apart(const std::vector<GpuVertex>& vertices, std::uint32_t first, std::uint32_t end) {
        const auto covers = [&](std::uint32_t one, std::uint32_t other) {  // no edge of either has them on its two sides
            for (const auto& [a, b] : {std::pair{one, other}, std::pair{other, one}}) {
                for (int edge = 0; edge < 3; ++edge) {
                    const GpuVertex &from = vertices[a + edge], &to = vertices[a + (edge + 1) % 3], &opposite = vertices[a + (edge + 2) % 3];
                    const auto side = [&](const GpuVertex& at) { return (to.x - from.x) * (at.y - from.y) - (to.y - from.y) * (at.x - from.x); };
                    const float inside = side(opposite);
                    if (inside == 0) return false;  // it has no area
                    bool all_outside = true;
                    for (int corner = 0; corner < 3; ++corner) all_outside &= side(vertices[b + corner]) * inside <= 0;
                    if (all_outside) return false;
                }
            }
            return true;
        };
        std::uint32_t at = first + 3;
        for (; at < end && at < first + 192; at += 3)
            for (std::uint32_t before = first; before < at; before += 3)
                if (covers(before, at)) return at - first;
        return at - first;
    }

    void draw(const Command& command, const List& list) {
        const Material& material = command.material;
        const bool sum = material.way == Way::kSum;
        if (summed != 0 && (!sum || summed != material.target || sum_mask != material.mask || material.depth_write)) end_sums();
        if (sum && summed == 0) begin_sums(material);
        const bool reads_frame = material.way == Way::kExact || material.date;
        const bool reads_itself = reads_frame || material.source == material.target;
        if (bound == nullptr || !(last == material)) set(material, sum, reads_frame);
        if (!reads_itself) {
            glDrawArrays(GL_TRIANGLES, static_cast<GLint>(command.first), static_cast<GLsizei>(command.count));
            settled = 0;
            return;
        }
        std::uint32_t step = command.count;
        for (std::uint32_t first = 0; first < command.count; first += step) {
            if (material.one_by_one) step = apart(list.vertices, command.first + first, command.first + command.count);
            const GLuint frame = readable(material.target);
            if (barrier == nullptr) {
                if (reads_frame) bind(1, frame, 0);
                if (material.source == material.target) bind(0, frame, sampler(material));
            }
            glDrawArrays(GL_TRIANGLES, static_cast<GLint>(command.first + first), static_cast<GLsizei>(step));
            if (!sum) settled = 0;
        }
    }

    void set(const Material& material, bool sum, bool reads_frame) {
        const Image& target = images[material.target];
        glBindFramebuffer(GL_FRAMEBUFFER, sum ? sums.framebuffer : framebuffer(material.target, material.depth));
        glViewport(0, 0, static_cast<GLsizei>(target.width), static_cast<GLsizei>(target.height));
        glEnable(GL_SCISSOR_TEST);
        const bool halves = material.texels == Texels::kHalves;
        const GLint left = halves ? 0 : static_cast<GLint>(material.scissor[0]), top = static_cast<GLint>(material.scissor[1]) / (halves ? 2 : 1);
        const GLint right = static_cast<GLint>(material.scissor[2]) + 1, bottom = (static_cast<GLint>(material.scissor[3]) + 1) / (halves ? 2 : 1);
        glScissor(left * scale, top * scale, std::max(right - left, 0) * scale, std::max(bottom - top, 0) * scale);
        if (material.depth != 0) {
            glEnable(GL_DEPTH_TEST);
            glDepthFunc(material.depth_test == gs::DepthTest::Gequal ? GL_GEQUAL : material.depth_test == gs::DepthTest::Greater ? GL_GREATER
                        : material.depth_test == gs::DepthTest::Never ? GL_NEVER : GL_ALWAYS);
            glDepthMask(material.depth_write);
        } else {
            glDisable(GL_DEPTH_TEST);
        }
        if (!material.colour_write) glColorMask(0, 0, 0, 0);
        else if (material.way == Way::kExact) glColorMask(1, 1, 1, 1);
        else colour_mask(material.mask);
        if (sum) {
            glEnable(GL_BLEND);
            glBlendFuncSeparate(GL_ONE, GL_ONE, GL_ONE, GL_ONE);
        } else if (material.way == Way::kBlend && material.blended) {
            glEnable(GL_BLEND);
            glBlendFuncSeparate(GL_ONE, kSourceOneColour, GL_ONE, GL_ZERO);
        } else {
            glDisable(GL_BLEND);
        }

        const Program& uniforms = program(material);
        glUseProgram(uniforms.name);
        const auto channels = [](GLint place, std::uint32_t value) {
            glUniform4f(place, static_cast<float>(value & 255), static_cast<float>(value >> 8 & 255), static_cast<float>(value >> 16 & 255), static_cast<float>(value >> 24));
        };
        const auto flag = [](bool value) { return value ? 1.0f : 0.0f; };
        glUniform4f(uniforms.target, static_cast<float>(target.width) / static_cast<float>(scale), static_cast<float>(target.height) / static_cast<float>(scale), static_cast<float>(scale), 0);
        glUniform4f(uniforms.size, material.texture_width, material.texture_height, flag(material.palette != 0), flag(material.take_texture_alpha));
        glUniform4f(uniforms.level, material.level_bias, material.level_scale, material.last_level, flag(material.replaced));
        glUniform4f(uniforms.wrap, material.wrap_s, material.wrap_t, static_cast<float>(material.offset_x), static_cast<float>(material.offset_y));
        glUniform4f(uniforms.region, static_cast<float>(material.region[0]), static_cast<float>(material.region[1]), static_cast<float>(material.region[2]), static_cast<float>(material.region[3]));
        glUniform4f(uniforms.function, static_cast<float>(material.function), flag(material.fogged), static_cast<float>(material.alpha_test), material.alpha_reference);
        channels(uniforms.fog_colour, material.fog_colour);
        glUniform4f(uniforms.blend, material.alpha.a, material.alpha.b, material.alpha.c, material.alpha.d);
        glUniform4f(uniforms.fixed, material.alpha.fix, flag(material.blended), flag(material.clamp_colour), material.set_alpha_bit ? 128.0f : 0.0f);
        glUniform4f(uniforms.gate, flag(material.alpha_gate), flag(material.datm), flag(material.from_high), flag(material.to_high));
        channels(uniforms.mask, halves ? material.half_mask : material.mask);

        if (material.texels == Texels::kMemory) bind(0, images[material.texture].texture, sampler(material));
        else if (material.texels != Texels::kNone) bind(0, images[material.source].texture, sampler(material));
        if (reads_frame) bind(1, target.texture, 0);
        if (material.palette != 0) bind(2, images[material.palette].texture, 0);
        last = material;
        bound = &last;
    }

    void show(const Command& command) {
        end_sums();
        const std::uint32_t width = command.width * static_cast<std::uint32_t>(scale), height = command.height * static_cast<std::uint32_t>(scale);
        if (picture == 0 || picture_width != width || picture_height != height) {
            Image image{picture, picture_framebuffer};
            make(image, GL_RGBA8, width, height, GL_RGBA, GL_UNSIGNED_BYTE);
            picture = image.texture;
            if (picture_framebuffer == 0) glGenFramebuffers(1, &picture_framebuffer);
            glBindFramebuffer(GL_FRAMEBUFFER, picture_framebuffer);
            glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, picture, 0);
            picture_width = width;
            picture_height = height;
        }
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, picture_framebuffer);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, framebuffer(command.number, 0));
        glDisable(GL_SCISSOR_TEST);
        glColorMask(1, 1, 1, 1);
        const GLint x = command.x * scale, y = command.y * scale, right = x + static_cast<GLint>(width), bottom = y + static_cast<GLint>(height);
        glBlitFramebuffer(x, y, right, bottom, 0, 0, static_cast<GLint>(width), static_cast<GLint>(height), GL_COLOR_BUFFER_BIT, GL_NEAREST);
        bound = nullptr;
    }

    void play(const List& list) {
        glBindVertexArray(array);
        glBindBuffer(GL_ARRAY_BUFFER, vertices);
        glBufferData(GL_ARRAY_BUFFER, static_cast<GLsizeiptr>(list.vertices.size() * sizeof(GpuVertex)), list.vertices.data(), GL_STREAM_DRAW);
        glEnable(kDepthClamp);
        glDisable(GL_CULL_FACE);
        glDisable(GL_STENCIL_TEST);
        glBlendEquation(GL_FUNC_ADD);
        bound = nullptr;
        settled = 0;
        for (const Command& command : list.commands) {
            switch (command.kind) {
                case Command::kDraw: draw(command, list); break;
                case Command::kBuffer: end_sums(); make_buffer(command); break;
                case Command::kTexture: make_texture(command, list); break;
                case Command::kDeleteTexture:
                    glDeleteTextures(1, &images[command.number].texture);
                    images.erase(command.number);
                    bound = nullptr;
                    break;
                case Command::kFill: end_sums(); fill(command, list); break;
                case Command::kShow: show(command); break;
            }
        }
        if (tracing) {
            std::map<std::string, int> kinds;
            for (const Command& command : list.commands) {
                if (command.kind != Command::kDraw) continue;
                const Material& material = command.material;
                char name[200];
                std::snprintf(name, sizeof name, "way %d texels %d date %d one by one %d mask %08x blend %d%d%d%d", int(material.way), int(material.texels), material.date, material.one_by_one,
                              material.mask, material.alpha.a, material.alpha.b, material.alpha.c, material.alpha.d);
                ++kinds[name];
                if (material.one_by_one) kinds[std::string(name) + " primitives"] += command.count / 3;
            }
            std::fprintf(stderr, "list: %zu commands, %zu vertices, %llu barriers\n", list.commands.size(), list.vertices.size(), static_cast<unsigned long long>(std::exchange(barriers, 0)));
            for (const auto& [name, count] : kinds) std::fprintf(stderr, "  %d %s\n", count, name.c_str());
        }
        // as the rest of the window's drawing expects it
        glBindVertexArray(0);
        for (GLuint unit = 0; unit < 4; ++unit) bind(unit, 0, 0);
        glActiveTexture(GL_TEXTURE0);
        glDisable(kDepthClamp);
        glDisable(GL_SCISSOR_TEST);
        glDisable(GL_DEPTH_TEST);
        glDisable(GL_BLEND);
        glColorMask(1, 1, 1, 1);
        glDepthMask(1);
        glUseProgram(0);
    }

    ~Player() {
        for (auto& [number, image] : images) glDeleteTextures(1, &image.texture);
        for (auto& [key, name] : framebuffers) glDeleteFramebuffers(1, &name);
        for (auto& [key, program] : programs) glDeleteProgram(program.name);
        for (auto& [key, name] : samplers) glDeleteSamplers(1, &name);
        for (Image* image : {&sums, &copy, &filler}) {
            if (image->texture != 0) glDeleteTextures(1, &image->texture);
            if (image->framebuffer != 0) glDeleteFramebuffers(1, &image->framebuffer);
        }
        if (picture != 0) glDeleteTextures(1, &picture);
        if (picture_framebuffer != 0) glDeleteFramebuffers(1, &picture_framebuffer);
        glDeleteProgram(sum_program);
        glDeleteShader(vertex_shader);
        glDeleteBuffers(1, &vertices);
        glDeleteVertexArrays(1, &array);
        glDeleteVertexArrays(1, &empty_array);
    }
};

GpuGs::~GpuGs() = default;

bool GpuGs::open(GetProcedure get, int scale, std::string& error) {
    m_player = std::make_unique<Player>();
    return m_player->open(get, std::clamp(scale, 1, 8), error);
}

bool GpuGs::play() {
    bool played = false;
    for (;;) {
        std::unique_ptr<List> list;
        {
            std::lock_guard<std::mutex> lock(m_shared->mutex);
            if (m_shared->ready.empty()) return played;
            list = std::move(m_shared->ready.front());
            m_shared->ready.pop_front();
        }
        m_shared->taken.notify_one();
        m_player->play(*list);
        played = true;
        list->vertices.clear();
        list->commands.clear();
        list->pixels.clear();
        std::lock_guard<std::mutex> lock(m_shared->mutex);
        m_shared->empty.push_back(std::move(list));
    }
}

bool GpuGs::copy_picture(unsigned framebuffer, const PicturePlace& place) {
    if (m_player->picture == 0) return false;
    glBindFramebuffer(GL_READ_FRAMEBUFFER, m_player->picture_framebuffer);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, framebuffer);
    glBlitFramebuffer(0, static_cast<GLint>(m_player->picture_height), static_cast<GLint>(m_player->picture_width), 0, place.left, place.bottom, place.right, place.top,
                      GL_COLOR_BUFFER_BIT, GL_LINEAR);
    return true;
}

bool GpuGs::read_picture(std::vector<std::uint8_t>& rgba, int& width, int& height) {
    if (m_player->picture == 0) return false;
    width = static_cast<int>(m_player->picture_width);
    height = static_cast<int>(m_player->picture_height);
    rgba.resize(static_cast<std::size_t>(width) * static_cast<std::size_t>(height) * 4);
    glBindFramebuffer(GL_READ_FRAMEBUFFER, m_player->picture_framebuffer);
    glPixelStorei(GL_PACK_ALIGNMENT, 4);
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, rgba.data());
    return glGetError() == GL_NO_ERROR;
}

}  // namespace sly2::host

// SPDX-License-Identifier: AGPL-3.0-or-later
// A software Graphics Synthesizer: see software_gs.h.

#include "software_gs.h"
#include "texture_check.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "common/parallel.h"

namespace sly2::host {

namespace gs = openrac::renderer::gs;

namespace {

constexpr std::uint32_t kBlocks = kGsMemoryBytes / 256;
constexpr int kBandLines = 16;
constexpr std::size_t kLongestQueue = 16384;

std::uint32_t field(std::uint64_t value, int first, int count) { return gs::bits(value, first, count); }

// ---- where a pixel is: within a page (8 KiB, 32 blocks), through the block's place in it and the pixel's place in the block

struct Layout {
    int width_bits, height_bits;       // of a page, in pixels
    int pixel_bits;                    // log2 of the bits of one pixel's slot
    std::vector<std::uint16_t> place;  // of a page's pixels, in pixels from the page's start
};

constexpr std::uint8_t kBlocksWide[4][8] = {{0, 1, 4, 5, 16, 17, 20, 21}, {2, 3, 6, 7, 18, 19, 22, 23}, {8, 9, 12, 13, 24, 25, 28, 29}, {10, 11, 14, 15, 26, 27, 30, 31}};
constexpr std::uint8_t kBlocksTall[8][4] = {{0, 2, 8, 10}, {1, 3, 9, 11}, {4, 6, 12, 14}, {5, 7, 13, 15}, {16, 18, 24, 26}, {17, 19, 25, 27}, {20, 22, 28, 30}, {21, 23, 29, 31}};
constexpr std::uint8_t kBlocksTallS[8][4] = {{0, 2, 16, 18}, {1, 3, 17, 19}, {8, 10, 24, 26}, {9, 11, 25, 27}, {4, 6, 20, 22}, {5, 7, 21, 23}, {12, 14, 28, 30}, {13, 15, 29, 31}};
constexpr std::uint8_t kColumnWords[2][8] = {{0, 1, 4, 5, 8, 9, 12, 13}, {2, 3, 6, 7, 10, 11, 14, 15}};

Layout make_layout32(int block_flip) {
    Layout layout{6, 5, 5, std::vector<std::uint16_t>(64 * 32)};
    for (int y = 0; y < 32; ++y)
        for (int x = 0; x < 64; ++x)
            layout.place[y * 64 + x] = (kBlocksWide[y / 8][x / 8] ^ block_flip) * 64 + (y % 8 / 2) * 16 + kColumnWords[y & 1][x & 7];
    return layout;
}

Layout make_layout16(const std::uint8_t (&blocks)[8][4], int block_flip) {
    Layout layout{6, 6, 4, std::vector<std::uint16_t>(64 * 64)};
    for (int y = 0; y < 64; ++y)
        for (int x = 0; x < 64; ++x)
            layout.place[y * 64 + x] = (blocks[y / 8][x / 16] ^ block_flip) * 128 + (y % 8 / 2) * 32 + kColumnWords[y & 1][x & 7] * 2 + (x >> 3 & 1);
    return layout;
}

// Indexed formats: a column's first two lines are in the even bytes (or nibbles) of its words, the other two in the odd ones; every
// other pair of lines is four words along.
int column_word(int x, int y) {
    const int column = y >> 2 & 3, line = y & 3;
    const bool shifted = ((line >> 1) ^ (column & 1)) != 0;
    return column * 16 + kColumnWords[line & 1][(shifted ? x + 4 : x) & 7];
}

Layout make_layout8() {
    Layout layout{7, 6, 3, std::vector<std::uint16_t>(128 * 64)};
    for (int y = 0; y < 64; ++y)
        for (int x = 0; x < 128; ++x)
            layout.place[y * 128 + x] = kBlocksWide[y / 16][x / 16] * 256 + column_word(x, y) * 4 + (y >> 1 & 1) + (x >> 3 & 1) * 2;
    return layout;
}

Layout make_layout4() {
    Layout layout{7, 7, 2, std::vector<std::uint16_t>(128 * 128)};
    for (int y = 0; y < 128; ++y)
        for (int x = 0; x < 128; ++x)
            layout.place[y * 128 + x] = kBlocksTall[y / 16][x / 32] * 512 + column_word(x, y) * 8 + (y >> 1 & 1) + (x >> 3 & 3) * 2;
    return layout;
}

const Layout kLayout32 = make_layout32(0), kLayout32Z = make_layout32(0x18), kLayout16 = make_layout16(kBlocksTall, 0),
             kLayout16S = make_layout16(kBlocksTallS, 0), kLayout16Z = make_layout16(kBlocksTall, 0x18), kLayout16SZ = make_layout16(kBlocksTallS, 0x18),
             kLayout8 = make_layout8(), kLayout4 = make_layout4();

const Layout& layout_of(std::uint8_t psm) {
    switch (psm) {
        case gs::kPsmct16: return kLayout16;
        case gs::kPsmct16s: return kLayout16S;
        case gs::kPsmz16: return kLayout16Z;
        case gs::kPsmz16s: return kLayout16SZ;
        case gs::kPsmz32: case gs::kPsmz24: return kLayout32Z;
        case gs::kPsmt8: return kLayout8;
        case gs::kPsmt4: return kLayout4;
        default: return kLayout32;
    }
}

// One line of a buffer: gives a pixel's number in the memory, counted in the format's pixels.
class Line {
public:
    Line(const Layout& layout, std::uint32_t block, std::uint32_t buffer_width, int y)
        : width_bits_(layout.width_bits), page_bits_(16 - layout.pixel_bits) {
        const std::uint32_t pages = layout.width_bits == 7 ? std::max(buffer_width >> 1, 1u) : buffer_width;
        const int block_bits = 11 - layout.pixel_bits;  // log2 of a block's pixels
        first_ = (block + (static_cast<std::uint32_t>(y) >> layout.height_bits) * pages * 32) << block_bits;
        last_ = (kBlocks << block_bits) - 1;
        place_ = &layout.place[(y & ((1 << layout.height_bits) - 1)) << layout.width_bits];
    }
    std::uint32_t operator[](int x) const {
        return (first_ + ((static_cast<std::uint32_t>(x) >> width_bits_) << page_bits_) + place_[x & ((1 << width_bits_) - 1)]) & last_;
    }

private:
    const std::uint16_t* place_;
    std::uint32_t first_, last_;
    int width_bits_, page_bits_;  // log2 of a page's width and of all its pixels
};

inline std::uint32_t pixel_index(const Layout& layout, std::uint32_t block, std::uint32_t buffer_width, int x, int y) {
    return Line(layout, block, buffer_width, y)[x];
}

int raster_bits(std::uint8_t psm) {  // of one pixel in a transfer
    switch (psm) {
        case gs::kPsmct24: case gs::kPsmz24: return 24;
        case gs::kPsmt8h: return 8;
        case gs::kPsmt4hl: case gs::kPsmt4hh: return 4;
        default: return gs::bits_per_pixel(psm);
    }
}

bool indexed(std::uint8_t psm) { return psm == gs::kPsmt8 || psm == gs::kPsmt4 || psm == gs::kPsmt8h || psm == gs::kPsmt4hl || psm == gs::kPsmt4hh; }
bool is16(std::uint8_t psm) { return psm == gs::kPsmct16 || psm == gs::kPsmct16s || psm == gs::kPsmz16 || psm == gs::kPsmz16s; }
bool is24(std::uint8_t psm) { return psm == gs::kPsmct24 || psm == gs::kPsmz24; }

std::uint32_t expand16(std::uint32_t value) { return (value & 0x1F) << 3 | (value & 0x3E0) << 6 | (value & 0x7C00) << 9; }

// A colour the memory holds as a texture gives it: the alpha of 24-bit and 16-bit texels comes from TEXA.
std::uint32_t texture_colour(std::uint8_t psm, std::uint32_t raw, std::uint8_t alpha_zero, std::uint8_t alpha_one, bool black_transparent) {
    if (is16(psm)) {
        const std::uint32_t alpha = (raw & 0x8000) != 0 ? alpha_one : (black_transparent && (raw & 0x7FFF) == 0) ? 0 : alpha_zero;
        return expand16(raw) | alpha << 24;
    }
    if (is24(psm)) {
        const std::uint32_t alpha = black_transparent && (raw & 0xFFFFFF) == 0 ? 0 : alpha_zero;
        return (raw & 0xFFFFFF) | alpha << 24;
    }
    return raw;
}

// The blocks a buffer's lines up to `lines` are in.
struct Range {
    std::uint32_t first, count;
    bool touches(const Range& other) const { return first < other.first + other.count && other.first < first + count; }
};
Range buffer_range(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int lines, int first_line = 0) {
    const Layout& layout = layout_of(psm);
    const std::uint32_t pages = layout.width_bits == 7 ? std::max((buffer_width + 1) >> 1, 1u) : std::max(buffer_width, 1u);
    const std::uint32_t first_page = static_cast<std::uint32_t>(first_line) >> layout.height_bits;
    return {block + first_page * pages * 32, (((static_cast<std::uint32_t>(std::max(lines, 1)) - 1) >> layout.height_bits) + 1 - first_page) * pages * 32};
}

int clamp255(int value) { return value < 0 ? 0 : value > 255 ? 255 : value; }

std::int64_t floor_divide(std::int64_t dividend, std::int64_t divisor) {  // divisor above 0
    const std::int64_t quotient = dividend / divisor;
    return dividend % divisor < 0 ? quotient - 1 : quotient;
}

void warn_once(bool& told, const char* what) {
    if (told) return;
    told = true;
    std::fprintf(stderr, "[warn] software GS: %s\n", what);
}

}  // namespace

GsPages gs_pages(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int first_line, int last_line) {
    const Range range = buffer_range(psm, block, buffer_width, last_line + 1, first_line);
    const std::uint32_t first = range.first / 32;
    return {first, (range.first + range.count + 31) / 32 - first};
}

GsPages gs_line_pages(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int line, int first, int last) {
    const std::uint32_t row = buffer_range(psm, block, buffer_width, line + 1, line).first, bits = static_cast<std::uint32_t>(layout_of(psm).width_bits);
    const std::uint32_t begin = row + (static_cast<std::uint32_t>(first) >> bits) * 32, end = row + ((static_cast<std::uint32_t>(last) >> bits) + 1) * 32;
    return {begin / 32, (end + 31) / 32 - begin / 32};
}

std::uint32_t gs_pixel_index(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int x, int y) {
    return pixel_index(layout_of(psm), block, buffer_width, x, y);
}

SoftwareGs::SoftwareGs() : memory_(new std::uint8_t[kGsMemoryBytes]()) {
    primitives_queue_.reserve(kLongestQueue);
    prmode_ = 0;
    if (std::getenv("SLY2_TRACE_TEXTURES") != nullptr) check_ = std::make_shared<TextureCheck>();
}

std::uint32_t SoftwareGs::get(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int x, int y) const {
    return get_from(memory_.get(), psm, block, buffer_width, x, y);
}

std::uint32_t SoftwareGs::get_from(const std::uint8_t* memory, std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int x, int y) {
    const std::uint32_t index = pixel_index(layout_of(psm), block, buffer_width, x, y);
    const auto word = [&] { std::uint32_t value; std::memcpy(&value, &memory[index * 4], 4); return value; };
    switch (psm) {
        case gs::kPsmct16: case gs::kPsmct16s: case gs::kPsmz16: case gs::kPsmz16s: {
            std::uint16_t value;
            std::memcpy(&value, &memory[index * 2], 2);
            return value;
        }
        case gs::kPsmt8: return memory[index];
        case gs::kPsmt4: return memory[index >> 1] >> ((index & 1) * 4) & 15;
        case gs::kPsmt8h: return word() >> 24;
        case gs::kPsmt4hl: return word() >> 24 & 15;
        case gs::kPsmt4hh: return word() >> 28;
        case gs::kPsmct24: case gs::kPsmz24: return word() & 0xFFFFFF;
        default: return word();
    }
}

void SoftwareGs::put(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, int x, int y, std::uint32_t value) {
    const std::uint32_t index = pixel_index(layout_of(psm), block, buffer_width, x, y);
    const auto merge = [&](std::uint32_t written, std::uint32_t bits) {
        std::uint32_t old;
        std::memcpy(&old, &memory_[index * 4], 4);
        old = (old & ~written) | (bits & written);
        std::memcpy(&memory_[index * 4], &old, 4);
    };
    switch (psm) {
        case gs::kPsmct16: case gs::kPsmct16s: case gs::kPsmz16: case gs::kPsmz16s: {
            const std::uint16_t half = static_cast<std::uint16_t>(value);
            std::memcpy(&memory_[index * 2], &half, 2);
            return;
        }
        case gs::kPsmt8: memory_[index] = static_cast<std::uint8_t>(value); return;
        case gs::kPsmt4: {
            std::uint8_t& byte = memory_[index >> 1];
            byte = (index & 1) != 0 ? (byte & 0x0F) | (value & 15) << 4 : (byte & 0xF0) | (value & 15);
            return;
        }
        case gs::kPsmt8h: merge(0xFF000000, value << 24); return;
        case gs::kPsmt4hl: merge(0x0F000000, value << 24); return;
        case gs::kPsmt4hh: merge(0xF0000000, value << 28); return;
        case gs::kPsmct24: case gs::kPsmz24: merge(0x00FFFFFF, value); return;
        default: std::memcpy(&memory_[index * 4], &value, 4); return;
    }
}

std::uint32_t SoftwareGs::peek(std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, int x, int y) {
    flush();
    return get(psm, block, buffer_width, x, y);
}

void SoftwareGs::read(std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, int x, int y, int width, int height, std::uint8_t* rgba) {
    flush();
    read_drawn(block, buffer_width, psm, x, y, width, height, rgba);
}

void SoftwareGs::read_drawn(std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, int x, int y, int width, int height, std::uint8_t* rgba) const {
    for (int line = 0; line < height; ++line) {
        if (layout_of(psm).pixel_bits == 5) {  // 24 and 32 bits a pixel: the words are the colours
            const Line pixels(layout_of(psm), block, buffer_width, y + line);
            for (int column = 0; column < width; ++column, rgba += 4) {
                std::uint32_t colour;
                std::memcpy(&colour, &memory_[pixels[x + column] * 4], 4);
                colour |= 0xFF000000;
                std::memcpy(rgba, &colour, 4);
            }
            continue;
        }
        for (int column = 0; column < width; ++column, rgba += 4) {
            const std::uint32_t colour = texture_colour(psm, get(psm, block, buffer_width, x + column, y + line), 0, 0, false) | 0xFF000000;
            std::memcpy(rgba, &colour, 4);
        }
    }
}

// ---- the GIF

void SoftwareGs::gif(const void* data, std::size_t bytes) {
    const std::uint8_t* at = static_cast<const std::uint8_t*>(data);
    std::size_t quadwords = bytes / 16;
    while (quadwords != 0) {
        std::uint64_t words[2];
        std::memcpy(words, at, 16);
        if (tag_left_ == 0) {
            tag_ = gs::GifTag::decode(words[0], words[1]);
            tag_register_ = 0;
            packed_q_ = 1;  // a colour before the tag's first ST takes this Q, whatever the last tag's was
            if (tag_.pre && tag_.flg == gs::GifTag::kPacked && tag_.nloop != 0) write_register(gs::kPrim, tag_.prim);
            const std::uint32_t registers = tag_.nloop * tag_.nreg;
            tag_left_ = tag_.flg == gs::GifTag::kPacked ? registers : tag_.flg == gs::GifTag::kReglist ? (registers + 1) / 2 : tag_.nloop;
            at += 16;
            --quadwords;
            continue;
        }
        if (tag_.flg == gs::GifTag::kPacked) {
            packed(tag_.reg(tag_register_), words[0], words[1]);
            if (++tag_register_ == tag_.nreg) tag_register_ = 0;
        } else if (tag_.flg == gs::GifTag::kReglist) {
            for (int half = 0; half < 2; ++half) {
                if (tag_register_ >= tag_.nloop * tag_.nreg) break;
                const std::uint32_t descriptor = tag_.reg(tag_register_++ % tag_.nreg);
                if (descriptor != gs::kPackedAd && descriptor != gs::kPackedNop) write_register(static_cast<std::uint8_t>(descriptor), words[half]);
            }
        } else {
            const std::size_t run = std::min<std::size_t>(quadwords, tag_left_);
            transfer_data(at, run * 16);
            at += run * 16;
            quadwords -= run;
            tag_left_ -= static_cast<std::uint32_t>(run);
            continue;
        }
        at += 16;
        --quadwords;
        --tag_left_;
    }
}

void SoftwareGs::packed(std::uint32_t descriptor, std::uint64_t low, std::uint64_t high) {
    switch (descriptor) {
        case gs::kPackedPrim: write_register(gs::kPrim, low & 0x7FF); return;
        case gs::kPackedRgbaq:
            current_.rgba[0] = static_cast<std::uint8_t>(low);
            current_.rgba[1] = static_cast<std::uint8_t>(low >> 32);
            current_.rgba[2] = static_cast<std::uint8_t>(high);
            current_.rgba[3] = static_cast<std::uint8_t>(high >> 32);
            current_.q = packed_q_;
            return;
        case gs::kPackedSt: {
            const std::uint32_t q = static_cast<std::uint32_t>(high);
            std::memcpy(&current_.s, &low, 4);
            std::memcpy(&current_.t, reinterpret_cast<const std::uint8_t*>(&low) + 4, 4);
            std::memcpy(&packed_q_, &q, 4);
            return;
        }
        case gs::kPackedUv:
            current_.u = field(low, 0, 14);
            current_.v = field(low, 32, 14);
            return;
        case gs::kPackedXyzf2:
            write_register(field(high, 47, 1) != 0 ? gs::kXyzf3 : gs::kXyzf2,
                           field(low, 0, 16) | std::uint64_t{field(low, 32, 16)} << 16 | std::uint64_t{field(high, 4, 24)} << 32 | std::uint64_t{field(high, 36, 8)} << 56);
            return;
        case gs::kPackedXyz2:
            write_register(field(high, 47, 1) != 0 ? gs::kXyz3 : gs::kXyz2, field(low, 0, 16) | std::uint64_t{field(low, 32, 16)} << 16 | high << 32);
            return;
        case gs::kPackedFog: current_.fog = static_cast<std::uint8_t>(field(high, 36, 8)); return;
        case gs::kPackedAd: write_register(static_cast<std::uint8_t>(high), low); return;
        case gs::kPackedNop: return;
        default: write_register(static_cast<std::uint8_t>(descriptor), low); return;
    }
}

void SoftwareGs::write_register(std::uint8_t address, std::uint64_t value) {
    const auto keep = [&](std::uint64_t& place) {
        if (place == value) return;
        place = value;
        state_dirty_ = true;
    };
    Context& context = context_[address & 1];  // of the pairs whose first register is even; the others say which below
    Context& other = context_[(address & 1) ^ 1];
    switch (address) {
        case gs::kPrim:
            keep(prim_);
            queued_ = 0;
            return;
        case gs::kRgbaq: {
            for (int channel = 0; channel < 4; ++channel) current_.rgba[channel] = static_cast<std::uint8_t>(value >> (channel * 8));
            const std::uint32_t q = static_cast<std::uint32_t>(value >> 32);
            std::memcpy(&current_.q, &q, 4);
            return;
        }
        case gs::kSt:
            std::memcpy(&current_.s, &value, 4);
            std::memcpy(&current_.t, reinterpret_cast<const std::uint8_t*>(&value) + 4, 4);
            return;
        case gs::kUv:
            current_.u = field(value, 0, 14);
            current_.v = field(value, 16, 14);
            return;
        case gs::kXyzf2: case gs::kXyzf3: case gs::kXyz2: case gs::kXyz3:
            current_.x = field(value, 0, 16);
            current_.y = field(value, 16, 16);
            if (address == gs::kXyzf2 || address == gs::kXyzf3) {
                current_.z = field(value, 32, 24);
                current_.fog = static_cast<std::uint8_t>(value >> 56);
            } else {
                current_.z = static_cast<std::uint32_t>(value >> 32);
            }
            kick(address == gs::kXyzf2 || address == gs::kXyz2);
            return;
        case gs::kTex0_1: case gs::kTex0_2:
            keep(context.tex0);
            load_clut(value);
            return;
        case gs::kTex2_1: case gs::kTex2_2: {
            constexpr std::uint64_t kWritten = 0xFFFFFFE003F00000;  // PSM and the CLUT's fields
            value = (context.tex0 & ~kWritten) | (value & kWritten);
            keep(context.tex0);
            load_clut(value);
            return;
        }
        case gs::kClamp1: case gs::kClamp2: keep(context.clamp); return;
        case gs::kFog: current_.fog = static_cast<std::uint8_t>(value >> 56); return;
        case gs::kTex1_1: case gs::kTex1_2: keep(context.tex1); return;
        case gs::kXyoffset1: case gs::kXyoffset2: keep(context.xyoffset); return;
        case gs::kPrmodecont:
            use_prim_ = (value & 1) != 0;
            state_dirty_ = true;
            return;
        case gs::kPrmode: keep(prmode_); return;
        case gs::kTexclut: texclut_ = value; return;
        case gs::kMiptbp1_1: case gs::kMiptbp1_2: keep(context.miptbp1); return;
        case gs::kMiptbp2_1: case gs::kMiptbp2_2: keep(context.miptbp2); return;
        case gs::kTexa:
            keep(texa_);
            palette_dirty_ = true;
            return;
        case gs::kFogcol: keep(fogcol_); return;
        case gs::kScissor1: case gs::kScissor2: keep(context.scissor); return;
        case gs::kAlpha1: case gs::kAlpha2: keep(context.alpha); return;
        case gs::kColclamp:
            clamp_colour_ = (value & 1) != 0;
            state_dirty_ = true;
            return;
        case gs::kTest1: case gs::kTest2: keep(other.test); return;
        case gs::kPabe:
            alpha_gate_ = (value & 1) != 0;
            state_dirty_ = true;
            return;
        case gs::kFba1: case gs::kFba2:
            context.fba = (value & 1) != 0;
            state_dirty_ = true;
            return;
        case gs::kFrame1: case gs::kFrame2: keep(context.frame); return;
        case gs::kZbuf1: case gs::kZbuf2: keep(context.zbuf); return;
        case gs::kBitbltbuf: bitbltbuf_ = value; return;
        case gs::kTrxpos: trxpos_ = value; return;
        case gs::kTrxreg: trxreg_ = value; return;
        case gs::kTrxdir: begin_transfer(field(value, 0, 2)); return;
        case gs::kHwreg: transfer_data(reinterpret_cast<const std::uint8_t*>(&value), 8); return;
        default: return;  // TEXFLUSH, DIMX, DTHE, SCANMSK, SIGNAL, FINISH, LABEL
    }
}

// ---- transfers

void SoftwareGs::begin_transfer(std::uint32_t direction) {
    if (check_ != nullptr) check_->transfer_ended(upload_pixels_);
    upload_.clear();
    upload_bytes_ = upload_pixels_ = 0;
    if (direction == 0) {
        const std::uint8_t psm = static_cast<std::uint8_t>(field(bitbltbuf_, 56, 6));
        upload_bytes_ = (std::size_t{field(trxreg_, 0, 12)} * field(trxreg_, 32, 12) * raster_bits(psm) + 7) / 8;
        if (check_ != nullptr) check_->transfer(field(bitbltbuf_, 32, 14), field(bitbltbuf_, 48, 6), psm, field(trxreg_, 0, 12), field(trxreg_, 32, 12));
    } else if (direction == 2) {
        move_local();
    } else if (direction == 1) {
        static bool told = false;
        warn_once(told, "a transfer to the host is not done");
    }
}

void SoftwareGs::transfer_data(const std::uint8_t* data, std::size_t bytes) {
    if (upload_bytes_ == 0) return;
    upload_.insert(upload_.end(), data, data + std::min(bytes, upload_bytes_ - upload_.size()));
    write_upload();
    if (upload_.size() == upload_bytes_) upload_bytes_ = 0;
}

// Pixels are written as they come: a transfer may end short of the size it gave. The game's one-colour palettes do, with 4 of their 8 pixels.
void SoftwareGs::write_upload() {
    flush();
    const std::uint32_t block = field(bitbltbuf_, 32, 14), buffer_width = field(bitbltbuf_, 48, 6);
    const std::uint8_t psm = static_cast<std::uint8_t>(field(bitbltbuf_, 56, 6));
    const std::size_t left = field(trxpos_, 32, 11), top = field(trxpos_, 48, 11), width = field(trxreg_, 0, 12), height = field(trxreg_, 32, 12);
    const std::size_t bits = raster_bits(psm), arrived = std::min(upload_.size() * 8 / bits, width * height);
    if (drawer_ != nullptr && arrived > upload_pixels_) tell_written(psm, block, buffer_width, left, top + upload_pixels_ / width, width, (arrived - 1) / width - upload_pixels_ / width + 1);
    for (; upload_pixels_ < arrived; ++upload_pixels_) {
        const std::size_t position = upload_pixels_ * bits / 4;  // in nibbles
        const std::uint8_t* from = &upload_[position / 2];
        std::uint32_t value = 0;
        if (bits == 4) value = (position & 1) != 0 ? *from >> 4 : *from & 15;
        else std::memcpy(&value, from, bits / 8);
        const int x = static_cast<int>((left + upload_pixels_ % width) & 2047), y = static_cast<int>((top + upload_pixels_ / width) & 2047);
        put(psm, block, buffer_width, x, y, value);
        if (check_ != nullptr) check_->wrote(psm, pixel_index(layout_of(psm), block, buffer_width, x, y));
    }
}

void SoftwareGs::tell_written(std::uint8_t psm, std::uint32_t block, std::uint32_t buffer_width, std::size_t left, std::size_t top, std::size_t width, std::size_t height) {
    if (width == 0 || height == 0) return;
    const std::size_t page_lines = std::size_t{1} << layout_of(psm).height_bits;
    for (std::size_t line = top; line < top + height; line = (line / page_lines + 1) * page_lines)
        drawer_->written(gs_line_pages(psm, block, buffer_width, static_cast<int>(line), static_cast<int>(left), static_cast<int>(left + width - 1)));
}

void SoftwareGs::move_local() {
    flush();
    const std::uint32_t from_block = field(bitbltbuf_, 0, 14), from_width = field(bitbltbuf_, 16, 6), to_block = field(bitbltbuf_, 32, 14),
                        to_width = field(bitbltbuf_, 48, 6);
    const std::uint8_t from_psm = static_cast<std::uint8_t>(field(bitbltbuf_, 24, 6)), to_psm = static_cast<std::uint8_t>(field(bitbltbuf_, 56, 6));
    const int from_x = field(trxpos_, 0, 11), from_y = field(trxpos_, 16, 11), to_x = field(trxpos_, 32, 11), to_y = field(trxpos_, 48, 11),
              direction = field(trxpos_, 59, 2), width = field(trxreg_, 0, 12), height = field(trxreg_, 32, 12);
    if (drawer_ != nullptr) tell_written(to_psm, to_block, to_width, static_cast<std::size_t>(to_x), static_cast<std::size_t>(to_y), static_cast<std::size_t>(width), static_cast<std::size_t>(height));
    if (check_ != nullptr) check_->transfer(to_block, to_width, to_psm, static_cast<std::uint32_t>(width), static_cast<std::uint32_t>(height));
    for (int line = 0; line < height; ++line) {
        const int y = (direction & 1) != 0 ? height - 1 - line : line;
        for (int column = 0; column < width; ++column) {
            const int x = (direction & 2) != 0 ? width - 1 - column : column;
            if (check_ != nullptr) check_->wrote(to_psm, pixel_index(layout_of(to_psm), to_block, to_width, (to_x + x) & 2047, (to_y + y) & 2047));
            put(to_psm, to_block, to_width, (to_x + x) & 2047, (to_y + y) & 2047, get(from_psm, from_block, from_width, (from_x + x) & 2047, (from_y + y) & 2047));
        }
    }
    if (check_ != nullptr) check_->transfer_ended(static_cast<std::size_t>(width) * static_cast<std::size_t>(height));
}

// ---- the CLUT buffer: 512 half words; a 32-bit entry keeps its high half 256 further on

void SoftwareGs::load_clut(std::uint64_t value) {
    const gs::Tex0 tex0 = gs::Tex0::decode(value);
    bool load = false;
    switch (tex0.cld) {
        case 1: load = true; break;
        case 2: case 3:
            load = true;
            (tex0.cld == 2 ? cbp0_ : cbp1_) = tex0.cbp;
            break;
        case 4: case 5: {
            std::uint32_t& kept = tex0.cld == 4 ? cbp0_ : cbp1_;
            load = kept != tex0.cbp;
            kept = tex0.cbp;
            break;
        }
        default: break;
    }
    if (!load || !indexed(tex0.psm)) return;
    if (!primitives_queue_.empty()) {  // they all draw into the same buffers, no line of them below queued_lines_
        const State& last = states_.back();
        const Range clut{tex0.cbp, 4};
        if (clut.touches(buffer_range(last.frame_psm, last.frame_block, last.frame_width, queued_lines_)) ||
            clut.touches(buffer_range(last.depth_psm, last.depth_block, last.frame_width, queued_lines_)))
            flush();
    }
    const int entries = tex0.psm == gs::kPsmt8 || tex0.psm == gs::kPsmt8h ? 256 : 16;
    const bool narrow = is16(tex0.cpsm);
    for (int entry = 0; entry < entries; ++entry) {
        std::uint32_t colour;
        if (tex0.csm) {
            colour = get(gs::kPsmct16, tex0.cbp, field(texclut_, 0, 6), field(texclut_, 6, 6) * 16 + entry, field(texclut_, 12, 10));
        } else {
            const int x = entries == 16 ? entry & 7 : (entry & 7) | (entry >> 1 & 8), y = entries == 16 ? entry >> 3 : (entry >> 4 & 14) | (entry >> 3 & 1);
            colour = get(tex0.cpsm, tex0.cbp, 1, x, y);
        }
        const std::uint32_t place = tex0.csa * 16 + entry;
        if (check_ != nullptr) {
            const int x = entries == 16 ? entry & 7 : (entry & 7) | (entry >> 1 & 8), y = entries == 16 ? entry >> 3 : (entry >> 4 & 14) | (entry >> 3 & 1);
            check_->colour_loaded(place, tex0.cpsm, tex0.cbp, pixel_index(layout_of(tex0.cpsm), tex0.cbp, 1, x, y));
        }
        if (narrow) {
            clut_[place & 511] = static_cast<std::uint16_t>(colour);
        } else {
            clut_[place & 255] = static_cast<std::uint16_t>(colour);
            clut_[(place & 255) + 256] = static_cast<std::uint16_t>(colour >> 16);
        }
    }
    palette_dirty_ = true;
    state_dirty_ = true;
}

std::uint32_t SoftwareGs::make_palette(std::uint8_t psm, std::uint8_t clut_psm, std::uint32_t offset) {
    const bool wide = psm == gs::kPsmt8 || psm == gs::kPsmt8h;
    const std::uint64_t key = clut_psm | offset << 8 | (wide ? 1u << 16 : 0);
    if (!palette_dirty_ && key == palette_key_ && !palettes_.empty()) return static_cast<std::uint32_t>(palettes_.size() - 1);
    palette_dirty_ = false;
    palette_key_ = key;
    palettes_.emplace_back();
    if (check_ != nullptr) check_->palette_made(offset * 16, wide ? 256 : 16);
    const std::uint8_t alpha_zero = static_cast<std::uint8_t>(field(texa_, 0, 8)), alpha_one = static_cast<std::uint8_t>(field(texa_, 32, 8));
    for (std::uint32_t entry = 0; entry < (wide ? 256u : 16u); ++entry) {
        const std::uint32_t place = offset * 16 + entry;
        const std::uint32_t raw = is16(clut_psm) ? clut_[place & 511] : clut_[place & 255] | std::uint32_t{clut_[(place & 255) + 256]} << 16;
        palettes_.back()[entry] = texture_colour(clut_psm, raw, alpha_zero, alpha_one, field(texa_, 15, 1) != 0);
    }
    return static_cast<std::uint32_t>(palettes_.size() - 1);
}

// ---- vertices

void SoftwareGs::kick(bool draw) {
    queue_[queued_++] = current_;
    const gs::PrimKind kind = static_cast<gs::PrimKind>(prim_ & 7);
    switch (kind) {
        case gs::PrimKind::Point:
            if (draw) emit(queue_[0], queue_[0], queue_[0], kind);
            queued_ = 0;
            return;
        case gs::PrimKind::Line: case gs::PrimKind::LineStrip: case gs::PrimKind::Sprite:
            if (queued_ < 2) return;
            if (draw) emit(queue_[0], queue_[1], queue_[1], kind);
            queued_ = 0;
            if (kind == gs::PrimKind::LineStrip) queue_[queued_++] = queue_[1];
            return;
        case gs::PrimKind::Triangle: case gs::PrimKind::TriangleStrip: case gs::PrimKind::TriangleFan:
            if (queued_ < 3) return;
            if (draw) emit(queue_[0], queue_[1], queue_[2], kind);
            queued_ = 0;
            if (kind == gs::PrimKind::TriangleStrip) {
                queue_[0] = queue_[1];
                queue_[1] = queue_[2];
                queued_ = 2;
            } else if (kind == gs::PrimKind::TriangleFan) {
                queue_[1] = queue_[2];
                queued_ = 2;
            }
            return;
        default: queued_ = 0; return;
    }
}

bool SoftwareGs::make_state() {
    const gs::Prim shape = gs::Prim::decode(use_prim_ ? prim_ : (prmode_ & ~std::uint64_t{7}) | (prim_ & 7));
    const Context& context = context_[shape.ctxt ? 1 : 0];
    State state{};
    const gs::Frame frame = gs::Frame::decode(context.frame);
    state.frame_block = frame.fbp * 32;
    state.frame_width = frame.fbw;
    state.frame_psm = frame.psm;
    state.frame_mask = is24(frame.psm) ? frame.fbmsk | 0xFF000000 : frame.fbmsk;
    state.depth_block = field(context.zbuf, 0, 9) * 32;
    state.depth_psm = static_cast<std::uint8_t>(field(context.zbuf, 24, 4) | 0x30);
    const gs::Scissor scissor = gs::Scissor::decode(context.scissor);
    state.scissor_x0 = scissor.x0;
    state.scissor_x1 = std::min<int>(scissor.x1, static_cast<int>(frame.fbw) * 64 - 1);
    state.scissor_y0 = scissor.y0;
    state.scissor_y1 = scissor.y1;
    state.test = gs::Test::decode(context.test);
    // a pixel that never passes the alpha test and then writes the frame only: the game's way to leave the depth alone
    const bool frame_only = state.test.ate && state.test.atst == gs::AlphaTest::Never &&
                            (state.test.afail == gs::AlphaFail::FbOnly || state.test.afail == gs::AlphaFail::RgbOnly);
    state.depth_write = field(context.zbuf, 32, 1) == 0 && state.test.zte && !frame_only;
    state.alpha = gs::Alpha::decode(context.alpha);
    state.textured = shape.tme;
    state.fogged = shape.fge;
    state.blended = shape.abe;
    state.smooth = shape.iip;
    state.texel_coordinates = shape.fst;
    state.clamp_colour = clamp_colour_;
    state.alpha_gate = alpha_gate_;
    state.set_alpha_bit = context.fba;
    state.fog_colour = static_cast<std::uint32_t>(fogcol_ & 0xFFFFFF);
    const int lines = state.scissor_y1 + 1;
    const Range colour = buffer_range(state.frame_psm, state.frame_block, state.frame_width, lines);
    const Range depth = buffer_range(state.depth_psm, state.depth_block, state.frame_width, lines);
    const bool uses_depth = state.depth_write || (state.test.zte && state.test.ztst >= gs::DepthTest::Gequal);
    bool reads_target = uses_depth && colour.touches(depth);
    if (shape.tme) {
        const gs::Tex0 tex0 = gs::Tex0::decode(context.tex0);
        state.texture_psm = tex0.psm;
        state.take_texture_alpha = tex0.tcc;
        state.function = tex0.tfx;
        state.width_bits = std::min(tex0.tw, 10u);
        state.height_bits = std::min(tex0.th, 10u);
        state.wrap_s = static_cast<std::uint8_t>(field(context.clamp, 0, 2));
        state.wrap_t = static_cast<std::uint8_t>(field(context.clamp, 2, 2));
        state.minimum_u = field(context.clamp, 4, 10);
        state.maximum_u = field(context.clamp, 14, 10);
        state.minimum_v = field(context.clamp, 24, 10);
        state.maximum_v = field(context.clamp, 34, 10);
        const std::uint32_t far_filter = field(context.tex1, 6, 3);
        state.fixed_level = field(context.tex1, 0, 1) != 0;
        state.linear_near = field(context.tex1, 5, 1) != 0;
        state.linear_far = far_filter == 1 || far_filter >= 4;
        state.levels_far = far_filter >= 2;
        state.last_level = std::min(field(context.tex1, 2, 3), 6u);
        state.level_shift = field(context.tex1, 19, 2);
        state.level_bias = static_cast<float>(static_cast<std::int32_t>(field(context.tex1, 32, 12) << 20) >> 20) / 16.0f;
        state.level_block[0] = tex0.tbp0;
        state.level_width[0] = tex0.tbw;
        for (int level = 1; level < 7; ++level) {
            const std::uint64_t bases = level < 4 ? context.miptbp1 : context.miptbp2;
            const int first = (level - 1) % 3 * 20;
            state.level_block[level] = field(bases, first, 14);
            state.level_width[level] = field(bases, first + 14, 6);
        }
        if (field(context.tex1, 9, 1) != 0 && state.last_level != 0) {
            static bool told = false;
            warn_once(told, "a texture asks for its levels' places to be worked out (MTBA), which is not done");
        }
        state.alpha_zero = static_cast<std::uint8_t>(field(texa_, 0, 8));
        state.alpha_one = static_cast<std::uint8_t>(field(texa_, 32, 8));
        state.black_transparent = field(texa_, 15, 1) != 0;
        const Range texture = buffer_range(tex0.psm, tex0.tbp0, tex0.tbw, std::min(1 << state.height_bits, 512));
        const bool levels_differ = state.levels_far && state.last_level != 0;
        state.one_level = !levels_differ && state.linear_near == state.linear_far;
        reads_target |= texture.touches(colour) || texture.touches(depth);  // the depth too when this state leaves it alone: others in the queue may not
    }
    if (!primitives_queue_.empty()) {
        const State& last = states_.back();
        const bool same_target = last.frame_block == state.frame_block && last.frame_width == state.frame_width && last.frame_psm == state.frame_psm &&
                                 last.depth_block == state.depth_block && last.depth_psm == state.depth_psm;
        if (!same_target || reads_target || serial_) flush();
    }
    if (shape.tme && indexed(state.texture_psm)) {
        const gs::Tex0 tex0 = gs::Tex0::decode(context.tex0);
        state.palette = make_palette(tex0.psm, tex0.cpsm, tex0.csa);
    }
    serial_ = reads_target;
    state_visible_ = state.scissor_x1 >= state.scissor_x0 && state.scissor_y1 >= state.scissor_y0;
    states_.push_back(state);
    state_dirty_ = false;
    return true;
}

void SoftwareGs::emit(const Vertex& first, const Vertex& second, const Vertex& third, gs::PrimKind kind) {
    if (kind == gs::PrimKind::TriangleStrip || kind == gs::PrimKind::TriangleFan) kind = gs::PrimKind::Triangle;
    if (kind == gs::PrimKind::LineStrip) kind = gs::PrimKind::Line;
    if (primitives_queue_.size() >= kLongestQueue) flush();
    if (state_dirty_ || states_.empty()) make_state();
    if (!state_visible_) return;
    const gs::Prim shape = gs::Prim::decode(use_prim_ ? prim_ : prmode_);
    const std::uint64_t offset = context_[shape.ctxt ? 1 : 0].xyoffset;
    const std::int32_t offset_x = field(offset, 0, 16), offset_y = field(offset, 32, 16);
    Primitive primitive{static_cast<std::uint32_t>(states_.size() - 1), kind, 0, 0, {first, second, third}};
    std::int32_t low_x = INT32_MAX, high_x = INT32_MIN, low_y = INT32_MAX, high_y = INT32_MIN;
    for (Vertex& vertex : primitive.vertices) {
        vertex.x -= offset_x;
        vertex.y -= offset_y;
        low_x = std::min(low_x, vertex.x);
        high_x = std::max(high_x, vertex.x);
        low_y = std::min(low_y, vertex.y);
        high_y = std::max(high_y, vertex.y);
    }
    const State& state = states_.back();
    primitive.first_line = std::max(low_y >> 4, state.scissor_y0);
    primitive.last_line = std::min((high_y >> 4) + 1, state.scissor_y1);
    if (primitive.first_line > primitive.last_line || (high_x >> 4) + 1 < state.scissor_x0 || (low_x >> 4) > state.scissor_x1) return;
    primitives_queue_.push_back(primitive);
    queued_lines_ = std::max(queued_lines_, primitive.last_line + 1);
    primitives_.store(primitives_.load(std::memory_order_relaxed) + 1, std::memory_order_relaxed);  // one thread counts
}

// ---- drawing

void SoftwareGs::flush() {
    if (check_ != nullptr && !primitives_queue_.empty()) check_->draw(*this, states_, primitives_queue_);
    if (drawer_ != nullptr && !primitives_queue_.empty()) {
        drawer_->draw(*this, states_, palettes_, primitives_queue_);
        primitives_queue_.clear();
        queued_lines_ = 0;
    }
    if (!primitives_queue_.empty()) {
        int first = INT32_MAX, last = 0;
        for (const Primitive& primitive : primitives_queue_) {
            first = std::min(first, primitive.first_line);
            last = std::max(last, primitive.last_line);
        }
        texture_memory_ = memory_.get();
        if (serial_ && !separate_texture(first, last)) {
            draw_band(first, last);
        } else {
            const int first_band = first / kBandLines, bands = last / kBandLines - first_band + 1;
            openrac::parallel::for_each(static_cast<std::size_t>(bands), [&](std::size_t band) {
                const int line = (first_band + static_cast<int>(band)) * kBandLines;
                draw_band(line, line + kBandLines - 1);
            });
        }
        primitives_queue_.clear();
        queued_lines_ = 0;
    }
    if (!states_.empty()) {
        states_.clear();
        palettes_.clear();
        if (check_ != nullptr) check_->forget_palettes();
        palette_dirty_ = true;
        state_dirty_ = true;
    }
}

// ---- textures

std::uint32_t SoftwareGs::word(std::uint32_t index) const {
    std::uint32_t value;
    std::memcpy(&value, &memory_[std::size_t{index} * 4], 4);
    return value;
}

void SoftwareGs::read_texture(const State& state, const Palette& palette, int level, std::uint32_t* colours) const {
    const int width = std::max(1 << state.width_bits >> level, 1), height = std::max(1 << state.height_bits >> level, 1);
    const std::uint8_t psm = state.texture_psm;
    for (int y = 0; y < height; ++y) {
        const Line line(layout_of(psm), state.level_block[level], state.level_width[level], y);
        for (int x = 0; x < width; ++x, ++colours) {
            if (psm == gs::kPsmt8) {
                *colours = palette[memory_[line[x]]];
            } else if (psm == gs::kPsmt4) {
                const std::uint32_t at = line[x];
                *colours = palette[memory_[at >> 1] >> ((at & 1) * 4) & 15];
            } else {
                const std::uint32_t raw = get(psm, state.level_block[level], state.level_width[level], x, y);
                *colours = indexed(psm) ? palette[raw] : texture_colour(psm, raw, state.alpha_zero, state.alpha_one, state.black_transparent);
            }
        }
    }
}

int SoftwareGs::wrapped(int at, int bits, int level, std::uint8_t mode, int low, int high) {
    const int size = std::max(1 << bits >> level, 1);
    switch (mode) {
        case 0: return at & (size - 1);
        case 1: return std::clamp(at, 0, size - 1);
        case 2: return std::clamp(at, low >> level, high >> level);
        default: return (at & (low >> level)) | (high >> level);
    }
}

// The colours at two columns of a line of the texture, which are inside it already.
void SoftwareGs::texels(const State& state, int level, int v, const int (&u)[2], int count, std::uint32_t* colours) const {
    const Line line(layout_of(state.texture_psm), state.level_block[level], state.level_width[level], v);
    switch (state.texture_psm) {
        case gs::kPsmt8:
            for (int index = 0; index < count; ++index) colours[index] = palettes_[state.palette][texture_memory_[line[u[index]]]];
            return;
        case gs::kPsmt4:
            for (int index = 0; index < count; ++index) {
                const std::uint32_t at = line[u[index]];
                colours[index] = palettes_[state.palette][texture_memory_[at >> 1] >> ((at & 1) * 4) & 15];
            }
            return;
        default:
            for (int index = 0; index < count; ++index) {
                const std::uint32_t raw = get_from(texture_memory_, state.texture_psm, state.level_block[level], state.level_width[level], u[index], v);
                colours[index] = indexed(state.texture_psm) ? palettes_[state.palette][raw]
                                                            : texture_colour(state.texture_psm, raw, state.alpha_zero, state.alpha_one, state.black_transparent);
            }
            return;
    }
}

std::uint32_t SoftwareGs::sample(const State& state, float s, float t, float q) const {
    float u = s / q, v = t / q;
    if (!(std::fabs(u) < 1e6f)) u = 0;  // also what is not a number
    if (!(std::fabs(v) < 1e6f)) v = 0;
    int level = 0;
    bool linear = state.linear_near;
    if (!state.one_level) {
        float detail = state.level_bias;
        if (!state.fixed_level) detail += -std::log2(std::fabs(q)) * static_cast<float>(1 << state.level_shift);
        if (detail > 0) {
            linear = state.linear_far;
            if (state.levels_far) level = std::clamp(static_cast<int>(detail + 0.5f), 0, state.last_level);
        }
    }
    if (level != 0) {
        u /= static_cast<float>(1 << level);
        v /= static_cast<float>(1 << level);
    }
    const auto column_of = [&](int at) { return wrapped(at, state.width_bits, level, state.wrap_s, state.minimum_u, state.maximum_u); };
    const auto line_of = [&](int at) { return wrapped(at, state.height_bits, level, state.wrap_t, state.minimum_v, state.maximum_v); };
    if (!linear) {
        std::uint32_t colour;
        texels(state, level, line_of(static_cast<int>(std::floor(v))), {column_of(static_cast<int>(std::floor(u))), 0}, 1, &colour);
        return colour;
    }
    const int fixed_u = static_cast<int>(std::floor(u * 16.0f)) - 8, fixed_v = static_cast<int>(std::floor(v * 16.0f)) - 8;
    const int column = fixed_u >> 4, line = fixed_v >> 4;
    const std::uint32_t right = fixed_u & 15, below = fixed_v & 15;
    const int columns[2] = {column_of(column), column_of(column + 1)};
    std::uint32_t corners[4];
    texels(state, level, line_of(line), columns, 2, corners);
    texels(state, level, line_of(line + 1), columns, 2, corners + 2);
    const std::uint32_t weights[4] = {(16 - right) * (16 - below), right * (16 - below), (16 - right) * below, right * below};
    std::uint32_t even = 0, odd = 0;  // two channels at a time: each sum is below 256 * 256
    for (int index = 0; index < 4; ++index) {
        even += (corners[index] & 0x00FF00FF) * weights[index];
        odd += (corners[index] >> 8 & 0x00FF00FF) * weights[index];
    }
    return (even >> 8 & 0x00FF00FF) | (odd & 0xFF00FF00);
}

// ---- one pixel

// The lines of the frame and of the depth buffer a run of pixels goes to.
struct SoftwareGs::Target {
    Line frame, depth;
    Target(const State& state, int y)
        : frame(layout_of(state.frame_psm), state.frame_block, state.frame_width, y), depth(layout_of(state.depth_psm), state.depth_block, state.frame_width, y) {}
};

// The depth and the destination's alpha are looked at first: they do not depend on the colour, and most pixels end there.
inline bool SoftwareGs::visible(const State& state, const Target& target, int x, std::uint32_t z, Pixel& pixel) const {
    pixel.depth_index = 0;
    if (state.test.zte) {
        const bool narrow_depth = is16(state.depth_psm);
        pixel.depth_index = target.depth[x];
        z = std::min(z, narrow_depth ? 0xFFFFu : is24(state.depth_psm) ? 0xFFFFFFu : 0xFFFFFFFFu);
        if (state.test.ztst == gs::DepthTest::Never) return false;
        if (state.test.ztst != gs::DepthTest::Always) {
            std::uint32_t old = 0;
            if (narrow_depth) std::memcpy(&old, &memory_[pixel.depth_index * 2], 2);
            else std::memcpy(&old, &memory_[pixel.depth_index * 4], 4);
            if (is24(state.depth_psm)) old &= 0xFFFFFF;
            if (state.test.ztst == gs::DepthTest::Gequal ? z < old : z <= old) return false;
        }
    }
    pixel.z = z;
    pixel.frame_index = target.frame[x];
    pixel.raw = 0;
    if (is16(state.frame_psm)) {
        std::memcpy(&pixel.raw, &memory_[pixel.frame_index * 2], 2);
        pixel.destination = expand16(pixel.raw) | (pixel.raw & 0x8000) << 16;
    } else {
        std::memcpy(&pixel.raw, &memory_[pixel.frame_index * 4], 4);
        pixel.destination = is24(state.frame_psm) ? (pixel.raw & 0xFFFFFF) | 0x80000000 : pixel.raw;
    }
    return !state.test.date || is24(state.frame_psm) || (pixel.destination >> 31 != 0) == state.test.datm;
}

inline void SoftwareGs::shade(const State& state, const Pixel& pixel, const Source& source) {
    const bool narrow_frame = is16(state.frame_psm), narrow_depth = is16(state.depth_psm);
    const std::uint32_t destination = pixel.destination, raw = pixel.raw, frame_index = pixel.frame_index, depth_index = pixel.depth_index;
    std::uint32_t z = pixel.z;
    int colour[4] = {source.rgba[0], source.rgba[1], source.rgba[2], source.rgba[3]};
    if (state.textured) {
        const std::uint32_t texture = sample(state, source.s, source.t, source.q);
        const int texture_alpha = static_cast<int>(texture >> 24), vertex_alpha = colour[3];
        for (int channel = 0; channel < 3; ++channel) {
            const int texture_channel = static_cast<int>(texture >> (channel * 8) & 255);
            if (state.function == gs::Tfx::Decal) colour[channel] = texture_channel;
            else colour[channel] = clamp255((colour[channel] * texture_channel >> 7) + (state.function == gs::Tfx::Modulate ? 0 : vertex_alpha));
        }
        if (state.take_texture_alpha) {
            if (state.function == gs::Tfx::Modulate) colour[3] = clamp255(vertex_alpha * texture_alpha >> 7);
            else if (state.function == gs::Tfx::Highlight) colour[3] = clamp255(vertex_alpha + texture_alpha);
            else colour[3] = texture_alpha;
        }
    }
    if (state.fogged)
        for (int channel = 0; channel < 3; ++channel)
            colour[channel] = (source.fog * colour[channel] + (255 - source.fog) * static_cast<int>(state.fog_colour >> (channel * 8) & 255) + 128) >> 8;

    bool write_colour = true, write_depth = state.depth_write;
    std::uint32_t mask = state.frame_mask;
    if (state.test.ate) {
        bool passes = true;
        const int reference = state.test.aref;
        switch (state.test.atst) {
            case gs::AlphaTest::Never: passes = false; break;
            case gs::AlphaTest::Always: break;
            case gs::AlphaTest::Less: passes = colour[3] < reference; break;
            case gs::AlphaTest::Lequal: passes = colour[3] <= reference; break;
            case gs::AlphaTest::Equal: passes = colour[3] == reference; break;
            case gs::AlphaTest::Gequal: passes = colour[3] >= reference; break;
            case gs::AlphaTest::Greater: passes = colour[3] > reference; break;
            case gs::AlphaTest::Notequal: passes = colour[3] != reference; break;
        }
        if (!passes) {
            switch (state.test.afail) {
                case gs::AlphaFail::Keep: return;
                case gs::AlphaFail::FbOnly: write_depth = false; break;
                case gs::AlphaFail::ZbOnly: write_colour = false; break;
                case gs::AlphaFail::RgbOnly:
                    write_depth = false;
                    mask |= 0xFF000000;
                    break;
            }
        }
    }
    if (write_colour && mask != 0xFFFFFFFF) {
        if (state.blended && !(state.alpha_gate && colour[3] < 128)) {
            const int factor = state.alpha.c == 0 ? colour[3] : state.alpha.c == 1 ? static_cast<int>(destination >> 24) : state.alpha.fix;
            for (int channel = 0; channel < 3; ++channel) {
                const int choices[4] = {colour[channel], static_cast<int>(destination >> (channel * 8) & 255), 0, 0};
                colour[channel] = ((choices[state.alpha.a] - choices[state.alpha.b]) * factor >> 7) + choices[state.alpha.d];
            }
        }
        std::uint32_t result = 0;
        for (int channel = 0; channel < 3; ++channel)
            result |= static_cast<std::uint32_t>(state.clamp_colour ? clamp255(colour[channel]) : colour[channel] & 255) << (channel * 8);
        result |= static_cast<std::uint32_t>(colour[3] | (state.set_alpha_bit ? 0x80 : 0)) << 24;
        result = (result & ~mask) | (destination & mask);
        if (narrow_frame) {
            const std::uint16_t half = static_cast<std::uint16_t>((result >> 3 & 0x1F) | (result >> 6 & 0x3E0) | (result >> 9 & 0x7C00) | (result >> 16 & 0x8000));
            std::memcpy(&memory_[frame_index * 2], &half, 2);
        } else {
            if (is24(state.frame_psm)) result = (result & 0xFFFFFF) | (raw & 0xFF000000);
            std::memcpy(&memory_[frame_index * 4], &result, 4);
        }
    }
    if (write_depth) {
        if (narrow_depth) {
            const std::uint16_t half = static_cast<std::uint16_t>(z);
            std::memcpy(&memory_[depth_index * 2], &half, 2);
        } else {
            if (is24(state.depth_psm)) {
                std::uint32_t old;
                std::memcpy(&old, &memory_[depth_index * 4], 4);
                z = (z & 0xFFFFFF) | (old & 0xFF000000);
            }
            std::memcpy(&memory_[depth_index * 4], &z, 4);
        }
    }
}

// ---- primitives

// The queue has one state, whose texture may lie in the buffers it draws into. Says whether its bands can be drawn at the same time all
// the same: it reads none of the lines it draws, or no sprite reads what one before it has drawn. Then the texture is read from a copy
// made before the first of them, as the chip's texture buffer keeps what it has read until the game flushes it.
bool SoftwareGs::separate_texture(int first_line, int last_line) {
    const State& state = states_.back();
    const Range frame = buffer_range(state.frame_psm, state.frame_block, state.frame_width, last_line + 1, first_line);
    const Range depth = buffer_range(state.depth_psm, state.depth_block, state.frame_width, last_line + 1, first_line);
    const bool reads_depth = state.test.zte && state.test.ztst >= gs::DepthTest::Gequal;
    if ((state.depth_write || reads_depth) && frame.touches(depth)) return false;
    if (!state.textured) return true;
    const Range texture = buffer_range(state.texture_psm, state.level_block[0], state.level_width[0], 1 << state.height_bits);
    if (!texture.touches(frame) && !(state.depth_write && texture.touches(depth))) return true;

    constexpr std::size_t kMostSprites = 256;
    if (primitives_queue_.size() > kMostSprites || !state.texel_coordinates || !state.one_level) return false;
    struct Area {
        int left, top, right, bottom;  // the last two are outside
        bool touches(const Area& other) const { return left < other.right && other.left < right && top < other.bottom && other.top < bottom; }
    };
    const auto area = [](int x0, int y0, int x1, int y1, int margin) {  // from 12.4 corners
        return Area{(std::min(x0, x1) >> 4) - margin, (std::min(y0, y1) >> 4) - margin, ((std::max(x0, x1) + 15) >> 4) + margin, ((std::max(y0, y1) + 15) >> 4) + margin};
    };
    // Whether a pixel of the texture and one of the frame at the same place share memory; other pairs overlap at the buffers' ends only.
    const bool same_place = state.level_block[0] == state.frame_block && state.level_width[0] == state.frame_width;
    if (same_place && is16(state.texture_psm) != is16(state.frame_psm)) return false;
    if (state.depth_write && texture.touches(depth)) return false;
    std::vector<Area> drawn;
    int last_read = 0;
    for (const Primitive& primitive : primitives_queue_) {
        const Vertex &a = primitive.vertices[0], &b = primitive.vertices[1];
        if (primitive.kind != gs::PrimKind::Sprite) return false;
        const Area read = area(a.u, a.v, b.u, b.v, state.linear_near ? 1 : 0);
        if (read.right > 1 << state.width_bits || read.bottom > 1 << state.height_bits) return false;  // it wraps
        last_read = std::max(last_read, read.bottom);
        if (same_place)
            for (const Area& before : drawn)
                if (read.touches(before)) return false;
        drawn.push_back(area(a.x, a.y, b.x, b.y, 0));
    }
    if (texture_copy_ == nullptr) texture_copy_.reset(new std::uint8_t[kGsMemoryBytes]);
    const Range read = buffer_range(state.texture_psm, state.level_block[0], state.level_width[0], last_read);
    const std::size_t start = std::size_t{read.first % kBlocks} * 256, bytes = std::min<std::size_t>(std::size_t{read.count} * 256, kGsMemoryBytes);
    const std::size_t to_the_end = std::min(bytes, kGsMemoryBytes - start);
    std::memcpy(&texture_copy_[start], &memory_[start], to_the_end);
    std::memcpy(&texture_copy_[0], &memory_[0], bytes - to_the_end);  // it goes on at the memory's start
    texture_memory_ = texture_copy_.get();
    return true;
}

void SoftwareGs::draw_band(int first_line, int last_line) {
    for (const Primitive& primitive : primitives_queue_) {
        const int first = std::max(first_line, primitive.first_line), last = std::min(last_line, primitive.last_line);
        if (first > last) continue;
        const State& state = states_[primitive.state];
        switch (primitive.kind) {
            case gs::PrimKind::Triangle: draw_triangle(primitive, state, first, last); break;
            case gs::PrimKind::Sprite: draw_sprite(primitive, state, first, last); break;
            default: draw_line(primitive, state, first, last); break;
        }
    }
}

void SoftwareGs::draw_triangle(const Primitive& primitive, const State& state, int first_line, int last_line) {
    const Vertex* corner[3] = {&primitive.vertices[0], &primitive.vertices[1], &primitive.vertices[2]};
    std::int64_t area = std::int64_t{corner[1]->x - corner[0]->x} * (corner[2]->y - corner[0]->y) - std::int64_t{corner[2]->x - corner[0]->x} * (corner[1]->y - corner[0]->y);
    if (area == 0) return;
    if (area < 0) {
        std::swap(corner[1], corner[2]);
        area = -area;
    }
    // An edge from a to b: slope_x * x + slope_y * y + constant is above 0 inside (y grows down), and 0 on it belongs to the triangle
    // when the edge is a left or a top one.
    struct Edge { std::int64_t slope_x, slope_y, constant; } edges[3];
    for (int index = 0; index < 3; ++index) {
        const Vertex &a = *corner[index], &b = *corner[(index + 1) % 3];
        Edge& edge = edges[index];
        edge.slope_x = a.y - b.y;
        edge.slope_y = b.x - a.x;
        edge.constant = -(edge.slope_x * a.x + edge.slope_y * a.y);
        const bool left_or_top = edge.slope_x > 0 || (edge.slope_x == 0 && edge.slope_y > 0);
        if (!left_or_top) edge.constant -= 1;
    }
    // each value as a plane over the picture
    const Vertex &origin = *corner[0], &b = *corner[1], &c = *corner[2];
    const double scale = 16.0 / static_cast<double>(area);
    const double bx = b.x - origin.x, by = b.y - origin.y, cx = c.x - origin.x, cy = c.y - origin.y;
    struct Plane { double value, across, down; };
    const auto plane = [&](double at_origin, double at_b, double at_c) {
        const double to_b = at_b - at_origin, to_c = at_c - at_origin;
        return Plane{at_origin, (to_b * cy - to_c * by) * scale, (to_c * bx - to_b * cx) * scale};
    };
    enum { kZ, kFog, kRed, kGreen, kBlue, kAlpha, kS, kT, kQ, kPlanes };
    Plane planes[kPlanes];
    planes[kZ] = plane(origin.z, b.z, c.z);
    planes[kFog] = plane(origin.fog, b.fog, c.fog);
    const Vertex& flat = primitive.vertices[2];
    for (int channel = 0; channel < 4; ++channel)
        planes[kRed + channel] = state.smooth ? plane(origin.rgba[channel], b.rgba[channel], c.rgba[channel]) : Plane{static_cast<double>(flat.rgba[channel]), 0, 0};
    if (state.texel_coordinates) {
        planes[kS] = plane(origin.u / 16.0, b.u / 16.0, c.u / 16.0);
        planes[kT] = plane(origin.v / 16.0, b.v / 16.0, c.v / 16.0);
        planes[kQ] = {1, 0, 0};
    } else {
        const double width = 1 << state.width_bits, height = 1 << state.height_bits;
        planes[kS] = plane(origin.s * width, b.s * width, c.s * width);
        planes[kT] = plane(origin.t * height, b.t * height, c.t * height);
        planes[kQ] = plane(origin.q, b.q, c.q);
    }
    for (int y = first_line; y <= last_line; ++y) {
        std::int64_t left = state.scissor_x0, right = state.scissor_x1;
        bool empty = false;
        for (const Edge& edge : edges) {
            const std::int64_t rest = edge.slope_y * (y * 16) + edge.constant;
            if (edge.slope_x > 0) left = std::max(left, -floor_divide(rest, edge.slope_x * 16));
            else if (edge.slope_x < 0) right = std::min(right, floor_divide(rest, -edge.slope_x * 16));
            else if (rest < 0) empty = true;
        }
        if (empty || left > right) continue;
        const double from_x = static_cast<double>(left) - origin.x / 16.0, from_y = y - origin.y / 16.0;
        double value[kPlanes];
        for (int index = 0; index < kPlanes; ++index) value[index] = planes[index].value + planes[index].across * from_x + planes[index].down * from_y;
        const Target target(state, y);
        for (std::int64_t x = left; x <= right; ++x) {
            Pixel pixel;
            const std::uint32_t z = value[kZ] <= 0 ? 0 : value[kZ] >= 4294967295.0 ? 0xFFFFFFFF : static_cast<std::uint32_t>(value[kZ]);
            if (!visible(state, target, static_cast<int>(x), z, pixel)) {
                for (int index = 0; index < kPlanes; ++index) value[index] += planes[index].across;
                continue;
            }
            Source source;
            source.fog = static_cast<std::uint8_t>(clamp255(static_cast<int>(value[kFog])));
            for (int channel = 0; channel < 4; ++channel) source.rgba[channel] = static_cast<std::uint8_t>(clamp255(static_cast<int>(value[kRed + channel] + 1e-6)));
            source.s = static_cast<float>(value[kS]);
            source.t = static_cast<float>(value[kT]);
            source.q = static_cast<float>(value[kQ]);
            shade(state, pixel, source);
            for (int index = 0; index < kPlanes; ++index) value[index] += planes[index].across;
        }
    }
}

void SoftwareGs::draw_sprite(const Primitive& primitive, const State& state, int first_line, int last_line) {
    const Vertex &a = primitive.vertices[0], &b = primitive.vertices[1];
    const int left = std::max((std::min(a.x, b.x) + 15) >> 4, state.scissor_x0), right = std::min(((std::max(a.x, b.x) + 15) >> 4) - 1, state.scissor_x1);
    first_line = std::max((std::min(a.y, b.y) + 15) >> 4, first_line);
    last_line = std::min(((std::max(a.y, b.y) + 15) >> 4) - 1, last_line);
    if (left > right || first_line > last_line) return;
    Source source;
    std::memcpy(source.rgba, b.rgba, 4);
    source.fog = b.fog;
    source.q = 1;
    double s0, t0, s1, t1;
    if (state.texel_coordinates) {
        s0 = a.u / 16.0, t0 = a.v / 16.0, s1 = b.u / 16.0, t1 = b.v / 16.0;
    } else {
        const double q = b.q != 0 ? b.q : 1;
        s0 = a.s / q * (1 << state.width_bits), t0 = a.t / q * (1 << state.height_bits), s1 = b.s / q * (1 << state.width_bits), t1 = b.t / q * (1 << state.height_bits);
        source.q = static_cast<float>(q);
    }
    const double across = (s1 - s0) / ((b.x - a.x) / 16.0), down = (t1 - t0) / ((b.y - a.y) / 16.0);
    for (int y = first_line; y <= last_line; ++y) {
        source.t = static_cast<float>(t0 + (y - a.y / 16.0) * down) * source.q;
        const Target target(state, y);
        for (int x = left; x <= right; ++x) {
            Pixel pixel;
            if (!visible(state, target, x, b.z, pixel)) continue;
            source.s = static_cast<float>(s0 + (x - a.x / 16.0) * across) * source.q;
            shade(state, pixel, source);
        }
    }
}

void SoftwareGs::draw_line(const Primitive& primitive, const State& state, int first_line, int last_line) {
    const Vertex &a = primitive.vertices[0], &b = primitive.vertices[1];
    const int steps = primitive.kind == gs::PrimKind::Point ? 1 : std::max((std::max(std::abs(b.x - a.x), std::abs(b.y - a.y)) + 15) >> 4, 1);
    for (int step = 0; step < steps; ++step) {
        const double share = static_cast<double>(step) / steps;
        const auto between = [&](double from, double to) { return from + (to - from) * share; };
        const int x = static_cast<int>(std::floor(between(a.x, b.x) / 16.0 + 0.5)), y = static_cast<int>(std::floor(between(a.y, b.y) / 16.0 + 0.5));
        if (y < first_line || y > last_line || x < state.scissor_x0 || x > state.scissor_x1) continue;
        Pixel pixel;
        if (!visible(state, Target(state, y), x, static_cast<std::uint32_t>(between(a.z, b.z)), pixel)) continue;
        Source source;
        for (int channel = 0; channel < 4; ++channel) source.rgba[channel] = state.smooth ? static_cast<std::uint8_t>(between(a.rgba[channel], b.rgba[channel])) : b.rgba[channel];
        source.fog = static_cast<std::uint8_t>(between(a.fog, b.fog));
        if (state.texel_coordinates) {
            source.s = static_cast<float>(between(a.u, b.u) / 16.0);
            source.t = static_cast<float>(between(a.v, b.v) / 16.0);
            source.q = 1;
        } else {
            source.s = static_cast<float>(between(a.s, b.s)) * (1 << state.width_bits);
            source.t = static_cast<float>(between(a.t, b.t)) * (1 << state.height_bits);
            source.q = static_cast<float>(between(a.q, b.q));
        }
        shade(state, pixel, source);
    }
}

}  // namespace sly2::host

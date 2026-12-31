// SPDX-License-Identifier: AGPL-3.0-or-later
// Textures and palettes that a draw reads where they are not: see texture_check.h.

#include "texture_check.h"

#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdio>

namespace sly2::host {

namespace gs = openrac::renderer::gs;

namespace {

constexpr std::uint32_t kWords = kGsMemoryBytes / 4;
constexpr int kSamples = 32;  // across a texture's used part, and down it

std::string text(const char* format, ...) {
    char line[320];
    va_list arguments;
    va_start(arguments, format);
    std::vsnprintf(line, sizeof line, format, arguments);
    va_end(arguments);
    return line;
}

// The word of the memory that holds a pixel, given its number in pixels of the format's size.
std::uint32_t word_of(std::uint8_t psm, std::uint32_t pixel) {
    switch (psm) {
        case gs::kPsmct16: case gs::kPsmct16s: case gs::kPsmz16: case gs::kPsmz16s: return (pixel >> 1) % kWords;
        case gs::kPsmt8: return (pixel >> 2) % kWords;
        case gs::kPsmt4: return (pixel >> 3) % kWords;
        default: return pixel % kWords;
    }
}

bool known_format(std::uint8_t psm) {
    switch (psm) {
        case gs::kPsmct32: case gs::kPsmct24: case gs::kPsmct16: case gs::kPsmct16s: case gs::kPsmt8: case gs::kPsmt4: case gs::kPsmt8h: case gs::kPsmt4hl:
        case gs::kPsmt4hh: case gs::kPsmz32: case gs::kPsmz24: case gs::kPsmz16: case gs::kPsmz16s: return true;
        default: return false;
    }
}

// The colour's number that a word of the memory holds for a pixel; -1 for a format without a palette.
int colour_number(std::uint8_t psm, std::uint32_t pixel, std::uint32_t word) {
    switch (psm) {
        case gs::kPsmt8: return static_cast<int>(word >> (pixel & 3) * 8 & 255);
        case gs::kPsmt4: return static_cast<int>(word >> (pixel & 7) * 4 & 15);
        case gs::kPsmt8h: return static_cast<int>(word >> 24);
        case gs::kPsmt4hl: return static_cast<int>(word >> 24 & 15);
        case gs::kPsmt4hh: return static_cast<int>(word >> 28);
        default: return -1;
    }
}

// A texel as the texture's wrap mode gives it (the software GS's own rule).
int wrapped(int at, int size, std::uint8_t mode, int low, int high) {
    switch (mode) {
        case 0: return at & (size - 1);
        case 1: return std::clamp(at, 0, size - 1);
        case 2: return std::max(std::min(at, high), low);
        default: return (at & low) | high;
    }
}

}  // namespace

TextureCheck::TextureCheck() : written_by_(kWords, kNever) {}

void TextureCheck::tell(const std::string& fault) {
    if (told_.insert(fault).second) std::fprintf(stderr, "texture: %s\n", fault.c_str());
}

std::string TextureCheck::writer(std::uint32_t number) const {
    if (number == kNever) return "nothing";
    if (number == kDrawn) return "a primitive";
    const auto& [block, buffer_width, psm, width, height] = transfers_[number - 2];
    return text("a transfer to block %#x, format %#x, %ux%u", block, psm, width, height);
}

void TextureCheck::transfer(std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, std::uint32_t width, std::uint32_t height) {
    const Shape shape{block, buffer_width, psm, width, height};
    const auto [place, added] = transfer_numbers_.try_emplace(shape, static_cast<std::uint32_t>(transfers_.size() + 2));
    if (added) transfers_.push_back(shape);
    transfer_ = place->second;
    if (!known_format(psm)) tell(text("a transfer to block %#x has the unknown format %#x", block, psm));
}

void TextureCheck::wrote(std::uint8_t psm, std::uint32_t pixel) { written_by_[word_of(psm, pixel)] = transfer_; }

void TextureCheck::transfer_ended(std::size_t arrived) {
    if (transfer_ == kNever) return;
    const auto& [block, buffer_width, psm, width, height] = transfers_[transfer_ - 2];
    // the game's palettes of 12 colours or less leave out the end of their last line; a texel of such a colour is told by check()
    if (arrived < std::size_t{width} * height && std::size_t{width} * height > 16)
        tell(text("cut short: %s ended after %zu of %zu pixels", writer(transfer_).c_str(), arrived, std::size_t{width} * height));
    transfer_ = kNever;
}

void TextureCheck::colour_loaded(std::uint32_t place, std::uint8_t psm, std::uint32_t block, std::uint32_t pixel) {
    const std::uint32_t number = written_by_[word_of(psm, pixel)];
    colours_[place & 255] = {block, number, number >= 2 && std::get<0>(transfers_[number - 2]) == block};
}

void TextureCheck::palette_made(std::uint32_t first, int entries) {
    palettes_.emplace_back();
    for (int entry = 0; entry < entries; ++entry) palettes_.back()[static_cast<std::size_t>(entry)] = colours_[(first + static_cast<std::uint32_t>(entry)) & 255];
}

void TextureCheck::extend(Extent& extent, const SoftwareGs::State& state, const SoftwareGs::Primitive& primitive) const {
    const int count = primitive.kind == gs::PrimKind::Triangle ? 3 : primitive.kind == gs::PrimKind::Point ? 1 : 2;
    for (int index = 0; index < count; ++index) {
        const SoftwareGs::Vertex& vertex = primitive.vertices[index];
        float u = static_cast<float>(vertex.u) / 16, v = static_cast<float>(vertex.v) / 16;
        if (!state.texel_coordinates) {
            // a sprite has the Q of its second vertex
            const float q = primitive.kind == gs::PrimKind::Sprite ? primitive.vertices[1].q : vertex.q;
            u = vertex.s / q * static_cast<float>(1 << state.width_bits);
            v = vertex.t / q * static_cast<float>(1 << state.height_bits);
        }
        if (!std::isfinite(u) || !std::isfinite(v)) {
            extent.broken = true;
            continue;
        }
        const int x = vertex.x >> 4, y = vertex.y >> 4;
        if (!extent.used) {
            extent.used = true;
            extent.u0 = extent.u1 = u;
            extent.v0 = extent.v1 = v;
            extent.x0 = extent.x1 = x;
            extent.y0 = extent.y1 = y;
            continue;
        }
        extent.u0 = std::min(extent.u0, u);
        extent.u1 = std::max(extent.u1, u);
        extent.v0 = std::min(extent.v0, v);
        extent.v1 = std::max(extent.v1, v);
        extent.x0 = std::min(extent.x0, x);
        extent.x1 = std::max(extent.x1, x);
        extent.y0 = std::min(extent.y0, y);
        extent.y1 = std::max(extent.y1, y);
    }
}

void TextureCheck::check(const SoftwareGs& gs, const SoftwareGs::State& state, const Extent& extent) {
    const int width = 1 << state.width_bits, height = 1 << state.height_bits;
    const std::string name = text("%dx%d at block %#x, format %#x", width, height, state.level_block[0], state.texture_psm);
    if (!known_format(state.texture_psm)) {
        tell(name + ": unknown format");
        return;
    }
    if (extent.broken) tell(name + ": a coordinate is not a number");
    if (!extent.used) return;
    // a coordinate far outside goes round the whole texture
    const float left = std::clamp(extent.u0, -1.0f * width, 2.0f * width), right = std::clamp(extent.u1, -1.0f * width, 2.0f * width);
    const float top = std::clamp(extent.v0, -1.0f * height, 2.0f * height), bottom = std::clamp(extent.v1, -1.0f * height, 2.0f * height);
    const int levels = state.levels_far ? state.last_level + 1 : 1;
    for (int level = 0; level < levels; ++level) {
        const int level_width = std::max(width >> level, 1), level_height = std::max(height >> level, 1);
        std::map<std::uint32_t, int> wrong;
        const Colour* wrong_colour = nullptr;
        int samples = 0, wrong_colours = 0, wrong_number = 0;
        for (int row = 0; row < kSamples; ++row) {
            // the texels' middles: the far edge itself is not drawn
            const float down = (top + (bottom - top) * (static_cast<float>(row) + 0.5f) / kSamples) / static_cast<float>(1 << level);
            const int y = wrapped(static_cast<int>(std::floor(down)), level_height, state.wrap_t, state.minimum_v >> level, state.maximum_v >> level);
            for (int column = 0; column < kSamples; ++column, ++samples) {
                const float across = (left + (right - left) * (static_cast<float>(column) + 0.5f) / kSamples) / static_cast<float>(1 << level);
                const int x = wrapped(static_cast<int>(std::floor(across)), level_width, state.wrap_s, state.minimum_u >> level, state.maximum_u >> level);
                const std::uint32_t pixel = gs_pixel_index(state.texture_psm, state.level_block[level], state.level_width[level], x, y);
                const std::uint32_t word = word_of(state.texture_psm, pixel), number = written_by_[word];
                const int colour = colour_number(state.texture_psm, pixel, gs.word(word));
                if (colour >= 0 && !palettes_[state.palette][static_cast<std::size_t>(colour)].right) {
                    wrong_colour = &palettes_[state.palette][static_cast<std::size_t>(colour)];
                    wrong_number = colour;
                    ++wrong_colours;
                }
                if (number < 2 || std::get<0>(transfers_[number - 2]) != state.level_block[level]) ++wrong[number];
            }
        }
        const std::string place = text("; drawn at %d,%d to %d,%d in block %#x", extent.x0, extent.y0, extent.x1, extent.y1, state.frame_block);
        // told once for each texture and writer, with the numbers of the first time
        if (wrong_colour != nullptr) {
            const std::string fault = name + text(": its palette at block %#x was written by %s", wrong_colour->block, writer(wrong_colour->written_by).c_str());
            if (told_.insert(fault).second)
                std::fprintf(stderr, "texture: %s; %d of %d samples, one of colour %d%s\n", fault.c_str(), wrong_colours, samples, wrong_number, place.c_str());
        }
        if (wrong.empty()) continue;
        if (wrong.size() == 1 && wrong.begin()->first == kDrawn && wrong.begin()->second == samples) {
            tell(text("(a picture the game drew: block %#x, format %#x)", state.level_block[level], state.texture_psm));
            continue;
        }
        const auto most = std::max_element(wrong.begin(), wrong.end(), [](const auto& one, const auto& other) { return one.second < other.second; });
        int total = 0;
        for (const auto& [number, count] : wrong) total += count;
        const std::string fault = name + text(", level %d: written by %s", level, writer(most->first).c_str());
        if (told_.insert(fault).second)
            std::fprintf(stderr, "texture: %s; %d of %d samples%s\n", fault.c_str(), total, samples, place.c_str());
    }
}

void TextureCheck::mark_drawn(const SoftwareGs::State& state, int first_line, int last_line) {
    const auto mark = [&](std::uint8_t psm, std::uint32_t block) {
        const GsPages pages = gs_pages(psm, block, state.frame_width, first_line, last_line);
        for (std::uint32_t word = pages.first * 2048; word < (pages.first + pages.count) * 2048; ++word) written_by_[word % kWords] = kDrawn;
    };
    if (state.frame_mask != 0xFFFFFFFF) mark(state.frame_psm, state.frame_block);
    if (state.depth_write) mark(state.depth_psm, state.depth_block);
}

void TextureCheck::draw(const SoftwareGs& gs, const std::vector<SoftwareGs::State>& states, const std::vector<SoftwareGs::Primitive>& primitives) {
    for (std::size_t first = 0; first < primitives.size();) {
        const SoftwareGs::State& state = states[primitives[first].state];
        Extent extent{};
        std::size_t next = first;
        for (; next < primitives.size() && primitives[next].state == primitives[first].state; ++next)
            if (state.textured) extend(extent, state, primitives[next]);
        if (state.textured) check(gs, state, extent);
        first = next;
    }
    // they all draw into the same buffers
    int first_line = INT32_MAX, last_line = 0;
    for (const SoftwareGs::Primitive& primitive : primitives) {
        first_line = std::min(first_line, primitive.first_line);
        last_line = std::max(last_line, primitive.last_line);
    }
    std::set<std::tuple<std::uint32_t, bool>> marked;
    for (const SoftwareGs::Primitive& primitive : primitives) {
        const SoftwareGs::State& state = states[primitive.state];
        if (marked.emplace(state.frame_mask, state.depth_write).second) mark_drawn(state, first_line, last_line);
    }
}

}  // namespace sly2::host

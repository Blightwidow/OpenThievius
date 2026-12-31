// SPDX-License-Identifier: AGPL-3.0-or-later
// SLY2_TRACE_TEXTURES=1: tells which draws take their texels or their palette from memory that does not hold them. For each word of the GS's
// memory it remembers which transfer wrote it last, or that a primitive did, and compares that with what a draw reads. Each fault is printed
// once, as "texture: ...". It sees nothing wrong with an older texture that lies at the same place with the same shape.
#pragma once

#include <array>
#include <cstdint>
#include <map>
#include <set>
#include <string>
#include <tuple>
#include <vector>

#include "software_gs.h"

namespace sly2::host {

class TextureCheck {
public:
    TextureCheck();

    // A transfer into the memory: its rectangle is given first, then each pixel by its number in the memory.
    void transfer(std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, std::uint32_t width, std::uint32_t height);
    void wrote(std::uint8_t psm, std::uint32_t pixel);
    // The transfer is over, with `arrived` of its pixels.
    void transfer_ended(std::size_t arrived);

    // A colour of a palette is read from the memory into the palette buffer.
    void colour_loaded(std::uint32_t place, std::uint8_t psm, std::uint32_t block, std::uint32_t pixel);
    // The next of the palettes that draw() is given is taken from the palette buffer as it is now.
    void palette_made(std::uint32_t first, int entries);
    void forget_palettes() { palettes_.clear(); }
    // These primitives are about to be drawn with what the memory holds now.
    void draw(const SoftwareGs& gs, const std::vector<SoftwareGs::State>& states, const std::vector<SoftwareGs::Primitive>& primitives);

private:
    using Shape = std::tuple<std::uint32_t, std::uint32_t, std::uint8_t, std::uint32_t, std::uint32_t>;  // block, buffer width, format, width, height
    // Where the texels of a state are taken from, and the pixels it reaches.
    struct Extent {
        float u0, u1, v0, v1;
        int x0, x1, y0, y1;
        bool used = false, broken = false;
    };
    static constexpr std::uint32_t kNever = 0, kDrawn = 1;  // what a word was written by; the others are transfers_[number - 2]
    // Where a colour of the palette buffer came from.
    struct Colour {
        std::uint32_t block = 0, written_by = kNever;
        bool right = false;
    };

    void extend(Extent& extent, const SoftwareGs::State& state, const SoftwareGs::Primitive& primitive) const;
    void check(const SoftwareGs& gs, const SoftwareGs::State& state, const Extent& extent);
    void mark_drawn(const SoftwareGs::State& state, int first_line, int last_line);
    std::string writer(std::uint32_t number) const;
    void tell(const std::string& fault);

    std::vector<std::uint32_t> written_by_;  // for each 32-bit word
    std::vector<Shape> transfers_;
    std::map<Shape, std::uint32_t> transfer_numbers_;
    std::uint32_t transfer_ = kNever;
    std::array<Colour, 256> colours_{};
    std::vector<std::array<Colour, 256>> palettes_;  // beside draw()'s
    std::set<std::string> told_;
};

}  // namespace sly2::host

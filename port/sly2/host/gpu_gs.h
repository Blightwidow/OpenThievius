// SPDX-License-Identifier: AGPL-3.0-or-later
// The GS's primitives drawn by the graphics card, at a multiple of the console's resolution.
//
// The software GS (software_gs.h) still reads the packets, keeps the registers, the palettes and the memory that transfers write to; it hands its
// primitives here. They are recorded on its thread as a list that stands on its own (vertices, decoded textures), and the thread of the OpenGL
// context plays the lists in their order.
//
// The chip draws into the memory it reads textures from. Here each frame buffer is a texture of its own, and every page of the memory has an owner:
// the memory, or the buffer drawn there last. A texture on a buffer's pages is read from the buffer, and a buffer whose pages a transfer wrote to is
// filled from the memory before it is used. What the chip does with a pixel's old value and OpenGL's blending cannot say (its bits masked one by
// one, sums that wrap, the test of its alpha, 16-bit pixels laid over 32-bit ones) is done by a shader that reads the buffer it draws into.
#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "picture_place.h"
#include "software_gs.h"

namespace sly2::host {

class GpuGs final : public GsDrawer {
public:
    using GetProcedure = void (*(*)(const char* name))();

    GpuGs();
    ~GpuGs() override;  // with the context current, if play() was called

    // On the software GS's side, one caller at a time.
    void draw(const SoftwareGs& gs, const std::vector<SoftwareGs::State>& states, const std::vector<SoftwareGs::Palette>& palettes,
              const std::vector<SoftwareGs::Primitive>& primitives) override;
    void written(GsPages pages) override;
    // The rectangle of a buffer the display shows now: ends the list. Waits while the player is several lists behind.
    void show(const SoftwareGs& gs, std::uint32_t block, std::uint32_t buffer_width, std::uint8_t psm, int x, int y, int width, int height);

    // On the context's thread, with OpenGL loaded.
    bool open(GetProcedure get, int scale, std::string& error);
    bool play();  // the lists that are ready; false when there was none
    // The last picture shown, over a rectangle of a frame, its first row at the top; false when there is none yet.
    bool copy_picture(unsigned framebuffer, const PicturePlace& place);
    // The same at the console's resolution, RGBA with the alpha the buffer has, top row first (for tests).
    bool read_picture(std::vector<std::uint8_t>& rgba, int& width, int& height);

private:
    struct Recorder;
    struct Player;
    struct Shared;
    std::unique_ptr<Shared> m_shared;
    std::unique_ptr<Recorder> m_recorder;
    std::unique_ptr<Player> m_player;
};

}  // namespace sly2::host

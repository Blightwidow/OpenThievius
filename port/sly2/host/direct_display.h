// SPDX-License-Identifier: AGPL-3.0-or-later
// The GIF channel into the port's direct renderer: the packets the game's DMA chains carry go to renderer/direct's GIF
// interpreter, which turns the GS register writes into draws (vertices in normalised device coordinates, one GPU state each).
// The interpreter makes no GL calls; a window and a GL context draw what it collects (platform/window).
#pragma once

#include <functional>
#include <mutex>

#include "renderer/direct.h"
#include "renderer/texture_pool.h"

namespace sly2::host {

class DirectDisplay {
public:
    explicit DirectDisplay(openrac::renderer::DirectConfig config = {});
    ~DirectDisplay();
    DirectDisplay(const DirectDisplay&) = delete;
    DirectDisplay& operator=(const DirectDisplay&) = delete;

    // The GIF channel feeds the interpreter (sly2_host_gs_connect's renderer hook); disconnect stops it.
    void connect();
    void disconnect();

    // The interpreter's frame so far, held still while the callback runs: the device thread feeds it as the game's chains run.
    void inspect(const std::function<void(const openrac::renderer::GifInterpreter&)>& callback);
    // Forget this frame's vertices and draws (the registers keep their values).
    void clear_frame();

    // Whether a packet was refused as malformed, and where.
    std::string error();

private:
    static void feed(void* context, const void* data, size_t bytes, const char* origin);

    openrac::renderer::TexturePool m_textures;
    openrac::renderer::GifInterpreter m_interpreter;
    std::mutex m_mutex;
};

}  // namespace sly2::host

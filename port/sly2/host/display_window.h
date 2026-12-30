// SPDX-License-Identifier: AGPL-3.0-or-later
// A window for the game's picture: SDL's window and its OpenGL context (platform/window), fed by the GIF channel in one of two ways.
// With `software`, the packets draw into a software GS's memory as they come (software_gs.h), and present() shows the buffer the
// display registers name: what the console would show. Otherwise the packets are queued, and present() draws them with the
// renderer's texture pool and the direct renderer (renderer/direct). present() runs on the thread that opened the window.
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

namespace sly2::host {

struct DisplayWindowConfig {
    std::string title = "OpenThievius - Sly 2";
    int width = 640;   // the window's client area
    int height = 448;
    bool fullscreen = false;  // starts over the whole display
    int picture_width = 640;  // the console's frame
    int picture_height = 448;
    bool hidden = false;  // never shown: checks
    bool vsync = true;
    bool software = false;  // the software GS instead of the direct renderer
    int scale = 0;  // with `software`: the graphics card draws in its place (gpu_gs.h), at this multiple of the console's resolution; 0: it does not
    bool repeat_last_frame = false;  // a present() with no new packets draws the last frame again (a demo; the game sends one each frame)
};

class DisplayWindow {
public:
    // Opens the window and makes its context current on this thread; null, and why in `error`, when it cannot.
    static std::unique_ptr<DisplayWindow> open(const DisplayWindowConfig& config, std::string& error);
    ~DisplayWindow();
    DisplayWindow(const DisplayWindow&) = delete;
    DisplayWindow& operator=(const DisplayWindow&) = delete;

    // The GIF channel's packets are queued for the next present(); disconnect stops that.
    void connect();
    void disconnect();

    // With `software`: keeps the picture the display registers show now, for the next present() (which otherwise reads it itself, and may
    // meet the game drawing the next one). From any thread.
    void capture();
    // Draw the packets queued since the last call into a cleared frame and show it. `after_draw` runs once the frame is drawn and
    // before it is shown, which is when read_pixel can read it (a frame that has been swapped is undefined). Returns how many bytes
    // of packets it drew.
    std::size_t present(const std::function<void()>& after_draw = {});

    // The colour of a pixel of the frame being drawn, counted from the top left of the drawable; false when it cannot be read.
    bool read_pixel(int x, int y, std::uint8_t rgba[4]);

    // The draws and vertices the interpreter made from the packets of the last present() (with `software`, the primitives for both).
    std::size_t last_draws() const;
    std::size_t last_vertices() const;

    // Bring the window to the front and give it the keyboard (a window opened from a terminal starts behind it).
    void raise();
    void toggle_fullscreen();

    // The whole frame being drawn as RGBA bytes, top row first (call from present()'s callback); false when it cannot be read.
    bool read_frame(std::vector<std::uint8_t>& rgba, int& width, int& height);

    int drawable_width() const;
    int drawable_height() const;
    const std::string& renderer_name() const;

private:
    DisplayWindow();
    void show_cursor_in_window();
    struct Impl;
    std::unique_ptr<Impl> m_impl;
};

}  // namespace sly2::host

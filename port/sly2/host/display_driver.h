// SPDX-License-Identifier: AGPL-3.0-or-later
// The display timing the game's frame loop waits on, and the moment a finished frame is shown.
//
// On the console the GS raises the vertical-blank interrupt (INTC cause 2) sixty times a second; the game's handler signals the
// semaphore SyncVBlank waits on, and its frame loop swaps the display environment (sceGsSwapDBuff writes the GS's DISPFB registers)
// when a frame is finished. The driver is that GS: a thread ticks at the display rate, toggles the field bit of the GS status
// register (CSR bit 13, which the game reads), sets the vertical-blank flag (bit 3), notes whether the DISPFB registers changed since
// the last tick (the game swapped buffers: a frame is finished) and raises the interrupt in the kernel model. pump(), on the thread
// that owns the window, waits for a tick and shows the frame, through the presenter (DisplayWindow::present), when one finished.
#pragma once

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <functional>
#include <mutex>
#include <thread>
#include <utility>

namespace sly2::host {

class DisplayDriver {
public:
    // What shows a frame (DisplayWindow::present, whose `after_draw` argument it passes on): empty, the driver only keeps the time and
    // counts the frames (a game with nothing to draw into, and the tests of the timing).
    using Presenter = std::function<void(const std::function<void()>& after_draw)>;

    explicit DisplayDriver(Presenter presenter = {}, double hertz = 60.0);
    ~DisplayDriver();
    DisplayDriver(const DisplayDriver&) = delete;
    DisplayDriver& operator=(const DisplayDriver&) = delete;

    // Called on the driver's thread at the tick that ends a frame's first period on the screen, before the game hears of the tick: the
    // buffer on the display is whole then, and the game does not draw into it. Set before start().
    void set_capture(std::function<void()> capture) { m_capture = std::move(capture); }
    void start();
    void stop();

    // On the window's thread: wait up to `timeout` for the next tick, then show the frame if the game finished one since the last
    // time. Returns whether a frame was shown. `after_draw` is passed to DisplayWindow::present.
    bool pump(std::chrono::milliseconds timeout, const std::function<void()>& after_draw = {});

    std::uint64_t vblanks() const { return m_vblanks.load(); }
    std::uint64_t flips() const { return m_flips.load(); }      // swaps of the display buffers the driver has seen
    std::uint64_t presented() const { return m_presented.load(); }

private:
    void run();

    Presenter m_presenter;
    std::function<void()> m_capture;
    std::chrono::nanoseconds m_period;
    std::thread m_thread;
    std::atomic<bool> m_running{false};
    std::atomic<std::uint64_t> m_vblanks{0};
    std::atomic<std::uint64_t> m_flips{0};
    std::atomic<std::uint64_t> m_presented{0};
    std::uint64_t m_flips_shown = 0;
    std::uint64_t m_vblanks_seen = 0;
    std::mutex m_mutex;
    std::condition_variable m_tick;
};

}  // namespace sly2::host

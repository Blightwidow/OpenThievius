// SPDX-License-Identifier: AGPL-3.0-or-later
// The software GS on a thread of its own, as the console's GS draws while VU1 works on the next primitives: what the GIF channel
// carries is queued, and drawn in its order. finish() is what a FINISH in the data waits for.
#pragma once

#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <thread>

#include "software_gs.h"

namespace sly2::host {

class GsThread {
public:
    GsThread();
    ~GsThread();  // draws what is still queued
    GsThread(const GsThread&) = delete;
    GsThread& operator=(const GsThread&) = delete;

    // Copies a run of whole quadwords, to be drawn once there is enough to wake the thread for, or at hand_over() or finish(). Waits when the queue
    // is full. A frame has thousands of runs, most of them of one VU1 packet: waking the thread for each took longer than copying them.
    void gif(const void* data, std::size_t bytes);
    // Lets the thread draw all that was copied before the call.
    void hand_over();
    // Returns when everything queued before the call is in the GS's memory.
    void finish();
    // Runs `use` while the thread is not drawing. What is queued may not be drawn yet.
    void with(const std::function<void(SoftwareGs&)>& use);

    // The GS while the thread may be drawing: for what it lets any thread do.
    const SoftwareGs& gs() const { return m_gs; }

private:
    // Bytes one after the other; it keeps its memory when it is emptied.
    struct Buffer {
        std::unique_ptr<std::uint8_t[]> bytes;
        std::size_t size = 0, capacity = 0;
        void append(const void* data, std::size_t count);
    };

    void run();
    void hand_over_gathered();  // with m_gathering held

    std::mutex m_gathering;  // for m_gathered; taken before m_mutex
    Buffer m_gathered;

    SoftwareGs m_gs;  // under m_drawing
    std::mutex m_drawing;
    std::mutex m_mutex;  // for what follows; never held while drawing
    std::condition_variable m_queued_more, m_drawn_more;
    Buffer m_queue;
    std::uint64_t m_bytes_queued = 0, m_bytes_drawn = 0;
    bool m_stop = false;
    std::thread m_thread;
};

}  // namespace sly2::host

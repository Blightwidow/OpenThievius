// SPDX-License-Identifier: AGPL-3.0-or-later
// The software GS on a thread of its own: see gs_thread.h.

#include "gs_thread.h"

#include <algorithm>
#include <cstring>
#include <utility>

namespace sly2::host {

namespace {
constexpr std::size_t kFullQueue = 32 * 1024 * 1024;  // several frames
}

void GsThread::Buffer::append(const void* data, std::size_t count) {
    if (size + count > capacity) {
        capacity = std::max(size + count, capacity * 2);
        std::unique_ptr<std::uint8_t[]> larger(new std::uint8_t[capacity]);
        if (size != 0) std::memcpy(larger.get(), bytes.get(), size);
        bytes = std::move(larger);
    }
    std::memcpy(bytes.get() + size, data, count);
    size += count;
}

GsThread::GsThread() : m_thread([this] { run(); }) {}

GsThread::~GsThread() {
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_stop = true;
    }
    m_queued_more.notify_all();
    m_thread.join();
}

void GsThread::gif(const void* data, std::size_t bytes) {
    std::unique_lock<std::mutex> lock(m_mutex);
    m_drawn_more.wait(lock, [this] { return m_queue.size < kFullQueue; });
    const bool sleeping = m_queue.size == 0;
    m_queue.append(data, bytes);
    m_bytes_queued += bytes;
    lock.unlock();
    if (sleeping) m_queued_more.notify_one();
}

void GsThread::finish() {
    std::unique_lock<std::mutex> lock(m_mutex);
    const std::uint64_t target = m_bytes_queued;
    m_drawn_more.wait(lock, [&] { return m_bytes_drawn >= target; });
}

void GsThread::with(const std::function<void(SoftwareGs&)>& use) {
    std::lock_guard<std::mutex> lock(m_drawing);
    use(m_gs);
}

void GsThread::run() {
    Buffer packets;
    std::unique_lock<std::mutex> lock(m_mutex);
    for (;;) {
        m_queued_more.wait(lock, [this] { return m_stop || m_queue.size != 0; });
        if (m_queue.size == 0) return;
        packets.size = 0;
        std::swap(packets, m_queue);
        lock.unlock();
        {
            std::lock_guard<std::mutex> drawing(m_drawing);
            m_gs.gif(packets.bytes.get(), packets.size);
            // The GS gathers primitives to draw them together; what finish() waits for has to be in the memory.
            m_gs.draw_queued();
        }
        lock.lock();
        m_bytes_drawn += packets.size;
        m_drawn_more.notify_all();
    }
}

}  // namespace sly2::host

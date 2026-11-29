// SPDX-License-Identifier: AGPL-3.0-or-later
// The GIF channel into the port's direct renderer: see direct_display.h.

#include "direct_display.h"

#include <cstdint>
#include <span>

#include "gs_bridge.h"

namespace sly2::host {

DirectDisplay::DirectDisplay(openrac::renderer::DirectConfig config) : m_interpreter(m_textures, config) {}

DirectDisplay::~DirectDisplay() { disconnect(); }

void DirectDisplay::connect() { sly2_host_gs_set_renderer(&DirectDisplay::feed, this); }

void DirectDisplay::disconnect() { sly2_host_gs_set_renderer(nullptr, nullptr); }

void DirectDisplay::inspect(const std::function<void(const openrac::renderer::GifInterpreter&)>& callback) {
    std::lock_guard<std::mutex> lock(m_mutex);
    callback(m_interpreter);
}

void DirectDisplay::clear_frame() {
    std::lock_guard<std::mutex> lock(m_mutex);
    m_interpreter.clear();
}

std::string DirectDisplay::error() {
    std::lock_guard<std::mutex> lock(m_mutex);
    return m_interpreter.error();
}

void DirectDisplay::feed(void* context, const void* data, size_t bytes, const char*) {
    auto* display = static_cast<DirectDisplay*>(context);
    std::lock_guard<std::mutex> lock(display->m_mutex);
    display->m_interpreter.gif(std::span<const std::uint8_t>(static_cast<const std::uint8_t*>(data), bytes));
}

}  // namespace sly2::host

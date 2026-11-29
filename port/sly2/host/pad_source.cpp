// SPDX-License-Identifier: AGPL-3.0-or-later

#include "pad_source.h"

#include <mutex>
#include <span>
#include <utility>

#include "pad_services.h"

namespace sly2::host {

namespace {

std::mutex g_mutex;
PadSnapshot g_snapshot;
PadRumble g_rumble;

int read_pad(void*, int port, int slot, std::uint8_t buffer[32]) {
    PadSnapshot snapshot;
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        snapshot = g_snapshot;
    }
    if (!snapshot) {
        return 0;
    }
    const openrac::platform::Pad pad = snapshot(port, slot);
    pad.write_read_buffer(std::span<std::uint8_t, openrac::platform::kPadBufferSize>(buffer, openrac::platform::kPadBufferSize));
    return pad.connected ? 1 : 0;
}

void rumble_pad(void*, int port, int slot, int small_motor, int large_motor) {
    PadRumble rumble;
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        rumble = g_rumble;
    }
    if (rumble) {
        rumble(port, slot, small_motor != 0, static_cast<std::uint8_t>(large_motor));
    }
}

}  // namespace

void use_platform_pad(PadSnapshot snapshot, PadRumble rumble) {
    const bool remove = !snapshot && !rumble;
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        g_snapshot = std::move(snapshot);
        g_rumble = std::move(rumble);
    }
    if (remove) {
        sly2_host_set_pad_source(nullptr);
        return;
    }
    const Sly2HostPadSource source{read_pad, rumble_pad, nullptr};
    sly2_host_set_pad_source(&source);
}

}  // namespace sly2::host

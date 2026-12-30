// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of the SDK's GS path calls: see gs_services.h.

#include "gs_services.h"

#include <chrono>
#include <thread>

#include "mmio.h"

namespace {
constexpr unsigned kGifControl = 0x1000A000;  // the GIF channel's CHCR
constexpr unsigned kStart = 0x100;
bool Busy() { return (sly2_host_mmio_read32(kGifControl) & kStart) != 0; }
}  // namespace

extern "C" {

void sceGsResetPath(void) {}

int sceGsSyncPath(int mode, int timeout) {
    if (mode != 0) return Busy() ? -1 : 0;
    const auto start = std::chrono::steady_clock::now();
    while (Busy()) {
        if (timeout != 0 && std::chrono::steady_clock::now() - start >= std::chrono::milliseconds(timeout)) return -1;
        std::this_thread::sleep_for(std::chrono::microseconds(50));
    }
    return 0;
}

}  // extern "C"

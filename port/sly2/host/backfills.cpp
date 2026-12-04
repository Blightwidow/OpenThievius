// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of assembly functions of Sly 2's game and SDK code that touch the EE's hardware (backfills.h).

#include "backfills.h"

#include <cstdint>
#include <cstring>
#include <unistd.h>

#include "kernel.h"

extern "C" {
extern unsigned char g_2dded0[];  // the game clock, 0x2DDED0 in retail (include/clock.h of the decompilation)
void InitClock(int* clock);

void StaticInitClock(void) {
    constexpr std::size_t kRate = 0x08;
    constexpr std::size_t kRateCopy = 0x0C;
    constexpr std::size_t kRateFactors = 0x18;
    constexpr int kRateFactorCount = 9;
    constexpr std::size_t kTicks = 0x48;
    constexpr std::size_t kStartCount = 0x50;

    const std::uint64_t start_count = TickReadCount();
    std::memcpy(g_2dded0 + kStartCount, &start_count, sizeof start_count);
    const std::uint64_t ticks = TickReadCount();
    std::memcpy(g_2dded0 + kTicks, &ticks, sizeof ticks);
    const float one = 1.0f;
    for (int index = 0; index < kRateFactorCount; ++index) {
        std::memcpy(g_2dded0 + kRateFactors + 4 * index, &one, sizeof one);
    }
    std::memcpy(g_2dded0 + kRateCopy, &one, sizeof one);
    std::memcpy(g_2dded0 + kRate, &one, sizeof one);
    InitClock(reinterpret_cast<int*>(g_2dded0));
}

void func_001A7630(void) {}

void StaticInitializeSidebagSlotheaps_thunk(void) {}
void func_0015CD48(void) {}
void InitStaticBitmapB_thunk(void) {}

int Vif1InterruptHandler(int) { return -1; }
void CbWrite__15CQueueOutputIpuiPv(void*, unsigned, void*) {}
void func_00242E48(void*) {}

}  // extern "C"

// The game's text output (printf and the like) goes through an OSTRM, a stream of 32-bit fields: the buffer's address and size, the
// position, the file descriptor at 0xC and the byte total at 0x10 (__5OSTRMi, __5OSTRMPvi). The decompilation defines the write call
// as a member of a class with another name and with host-sized fields, so a call by the stream's own name finds nothing. A stream with
// a file descriptor writes to the host's standard error here; a stream over a buffer (sprintf) cannot hold a host address in its
// 32-bit field, and is left to the decompilation's own functions.
struct OSTRM {
    int CbWrite(void* source, int count);
};

int OSTRM::CbWrite(void* source, int count) {
    auto* fields = reinterpret_cast<std::int32_t*>(this);
    if (count <= 0) return 0;
    std::int32_t& total = fields[4];
    const ssize_t written = write(2, source, static_cast<std::size_t>(count));
    if (written <= 0) return 0;
    total += static_cast<std::int32_t>(written);
    return static_cast<int>(written);
}

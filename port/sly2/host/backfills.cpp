// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of assembly functions of Sly 2's game and SDK code that touch the EE's hardware (backfills.h).

#include "backfills.h"

#include <cstdint>
#include <cstring>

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

int AllocZpr(void* zpr, int blocks) {
    int* cursor = reinterpret_cast<int*>(static_cast<unsigned char*>(zpr) + 4);
    const int first = *cursor;
    *cursor = first + blocks;
    return first;
}

int Vif1InterruptHandler(int) { return -1; }
void CbWrite__15CQueueOutputIpuiPv(void*, unsigned, void*) {}
void func_00242E48(void*) {}

}  // extern "C"

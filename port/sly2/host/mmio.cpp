// SPDX-License-Identifier: AGPL-3.0-or-later
// The device model behind the console registers: see mmio.h.

#include "mmio.h"

#include <atomic>
#include <chrono>
#include <cstring>
#include <mutex>
#include <thread>

#include "kernel.h"

extern "C" {
alignas(4096) char sly2_host_mmio[SLY2_HOST_MMIO_SIZE];
}

namespace {

constexpr uint32_t kChannelBase[SLY2_HOST_DMA_CHANNELS] = {
    0x10008000, 0x10009000, 0x1000A000, 0x1000B000, 0x1000B400, 0x1000C000, 0x1000C400, 0x1000C800, 0x1000D000, 0x1000D400};
constexpr uint32_t kControlStart = 0x100;  // CHCR.STR
constexpr uint32_t kDmacStatus = 0x1000E010;
constexpr uint32_t kGsStatus = 0x12001000;
constexpr uint64_t kGsRevision = 0x1B;  // CSR bits 16-23: sceGsResetGraph only records it
constexpr auto kPoll = std::chrono::microseconds(50);  // a frame starts several transfers, one after the other

struct Handler {
    Sly2DmaHandler function = nullptr;
    void* context = nullptr;
};

std::mutex g_mutex;
Handler g_handlers[SLY2_HOST_DMA_CHANNELS];
std::atomic<int> g_finished[SLY2_HOST_DMA_CHANNELS];
std::thread g_thread;
std::atomic<bool> g_running{false};

volatile uint32_t* Word(uint32_t address) {
    return reinterpret_cast<volatile uint32_t*>(sly2_host_mmio + (address - SLY2_HOST_MMIO_BASE));
}

void RunChannel(int channel) {
    const uint32_t base = kChannelBase[channel];
    Sly2DmaTransfer transfer{channel, *Word(base), *Word(base + 0x10), *Word(base + 0x20), *Word(base + 0x30)};
    Handler handler;
    {
        std::lock_guard<std::mutex> lock(g_mutex);
        handler = g_handlers[channel];
    }
    if (handler.function != nullptr) {
        handler.function(handler.context, &transfer);
    }
    *Word(base) = *Word(base) & ~kControlStart;
    *Word(kDmacStatus) = *Word(kDmacStatus) | (1u << channel);
    g_finished[channel]++;
    sly2_host_raise_dmac(channel);
}

void DeviceLoop() {
    while (g_running.load()) {
        for (int channel = 0; channel < SLY2_HOST_DMA_CHANNELS; ++channel) {
            if ((*Word(kChannelBase[channel]) & kControlStart) != 0) {
                RunChannel(channel);
            }
        }
        std::this_thread::sleep_for(kPoll);
    }
}

}  // namespace

extern "C" {

void sly2_host_mmio_reset(void) {
    std::memset(sly2_host_mmio, 0, sizeof sly2_host_mmio);
    sly2_host_mmio_write64(kGsStatus, kGsRevision << 16);
    for (auto& count : g_finished) count = 0;
}

void sly2_host_mmio_start(void) {
    if (g_running.exchange(true)) return;
    g_thread = std::thread(DeviceLoop);
}

void sly2_host_mmio_stop(void) {
    if (!g_running.exchange(false)) return;
    g_thread.join();
}

void sly2_host_dma_set_handler(int channel, Sly2DmaHandler handler, void* context) {
    if (channel < 0 || channel >= SLY2_HOST_DMA_CHANNELS) return;
    std::lock_guard<std::mutex> lock(g_mutex);
    g_handlers[channel] = {handler, context};
}

uint32_t sly2_host_mmio_read32(uint32_t address) { return *Word(address); }
uint64_t sly2_host_mmio_read64(uint32_t address) { return *reinterpret_cast<volatile uint64_t*>(Word(address)); }
void sly2_host_mmio_write32(uint32_t address, uint32_t value) { *Word(address) = value; }
void sly2_host_mmio_write64(uint32_t address, uint64_t value) { *reinterpret_cast<volatile uint64_t*>(Word(address)) = value; }
int sly2_host_dma_transfers(int channel) { return channel >= 0 && channel < SLY2_HOST_DMA_CHANNELS ? g_finished[channel].load() : 0; }

}  // extern "C"

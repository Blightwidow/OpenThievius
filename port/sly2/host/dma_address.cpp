// SPDX-License-Identifier: AGPL-3.0-or-later
// The DMA's view of memory and the GIF channel's chain walk: see dma_address.h.

#include "dma_address.h"

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <mutex>
#include <vector>

#if defined(__APPLE__)
#include <mach-o/dyld.h>
#include <mach-o/getsect.h>
extern "C" const struct mach_header_64 _mh_execute_header;
#elif defined(__linux__)
// the linker's names for the first and last byte of the program's data
extern "C" char __data_start, _end;
#endif

#include "mmio.h"
#include "trap.h"
#include "vif1.h"

namespace {

constexpr uint32_t kFirstAddress = 0x00010000;  // 0 is no address
constexpr uint32_t kRegionAlignment = 0x10000;
constexpr uint32_t kLimit = SLY2_HOST_SCRATCHPAD_ADDRESS;
constexpr int kReturnDepth = 2;  // the EE's call and ret nest twice

struct Region {
    uintptr_t base;
    size_t size;
    uint32_t address;
};

std::recursive_mutex g_mutex;
std::vector<Region> g_regions;
uint32_t g_next = kFirstAddress;
bool g_image_registered = false;
alignas(4096) uint8_t g_scratchpad[SLY2_HOST_SCRATCHPAD_SIZE];

Sly2GifSink g_sink = nullptr;
void* g_sink_context = nullptr;
void (*g_transfer_end)(void*) = nullptr;
void* g_transfer_end_context = nullptr;
std::atomic<int> g_gif_transfers{0};

constexpr uintptr_t kConsoleRamFirst = 0x100000;  // below it are the console's null page and kernel, not memory a game addresses
constexpr uintptr_t kConsoleRamSize = 0x2000000;  // the EE's 32 MiB of main memory

[[noreturn]] void Trap(const char* what, uintptr_t value) {
    char message[160];
    std::snprintf(message, sizeof message, "%s %#llx is in no region the DMA can reach", what, static_cast<unsigned long long>(value));
    sly2_host_trap(message);
    __builtin_trap();
}

uint32_t RegisterLocked(uintptr_t base, size_t size) {
    for (const Region& region : g_regions) {
        if (region.base == base && region.size == size) return region.address;
    }
    const uint32_t address = g_next;
    const uint64_t end = uint64_t{address} + size;
    if (end > kLimit) Trap("registering a region of", size);
    g_regions.push_back({base, size, address});
    g_next = static_cast<uint32_t>((end + kRegionAlignment - 1) & ~uint64_t{kRegionAlignment - 1});
    return address;
}

void RegisterImageLocked() {
    if (g_image_registered) return;
    g_image_registered = true;
#if defined(__APPLE__)
    unsigned long size = 0;
    const uint8_t* data = getsegmentdata(&_mh_execute_header, "__DATA", &size);
    if (data != nullptr) RegisterLocked(reinterpret_cast<uintptr_t>(data), size);
#elif defined(__linux__)
    RegisterLocked(reinterpret_cast<uintptr_t>(&__data_start), static_cast<size_t>(&_end - &__data_start));
#endif
}

void* Resolve(uint32_t address) {
    if (address == 0) return nullptr;
    if (address >= SLY2_HOST_SCRATCHPAD_ADDRESS && address < SLY2_HOST_SCRATCHPAD_ADDRESS + SLY2_HOST_SCRATCHPAD_SIZE) {
        return g_scratchpad + (address - SLY2_HOST_SCRATCHPAD_ADDRESS);
    }
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    for (const Region& region : g_regions) {
        if (address >= region.address && address - region.address < region.size) {
            return reinterpret_cast<void*>(region.base + (address - region.address));
        }
    }
    return nullptr;
}

// How many bytes of a run starting at the synthetic address lie in its region (the scratchpad counts as one).
size_t BytesInRegion(uint32_t address) {
    if (address >= SLY2_HOST_SCRATCHPAD_ADDRESS && address < SLY2_HOST_SCRATCHPAD_ADDRESS + SLY2_HOST_SCRATCHPAD_SIZE) {
        return SLY2_HOST_SCRATCHPAD_ADDRESS + SLY2_HOST_SCRATCHPAD_SIZE - address;
    }
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    for (const Region& region : g_regions) {
        if (address >= region.address && address - region.address < region.size) return region.size - (address - region.address);
    }
    return 0;
}

// One chain from its first tag. A tag is two doublewords: QWC in bits 0-15, the id in bits 28-30, the address in bits 32-62
// and the scratchpad flag in bit 63 of the first.
using Delivery = void (*)(const void* data, uint32_t quadwords);

void ToGifSink(const void* data, uint32_t quadwords) { g_sink(g_sink_context, data, quadwords); }

// VIF1 (DMA channel 1): the stream is VIF codes (vif1.h), and the GIF data in it goes to the same sink.
void VifToGif(void*, const void* data, uint32_t quadwords) {
    if (g_sink != nullptr) g_sink(g_sink_context, data, quadwords);
}

sly2::host::Vif1& Vif() {
    static sly2::host::Vif1 vif(VifToGif, nullptr);
    return vif;
}

std::atomic<void (*)()> g_vif_interrupt{nullptr};

void RaiseVifInterrupt() {
    if (void (*const interrupt)() = g_vif_interrupt.load()) interrupt();
}

void ToVif(const void* data, uint32_t quadwords) { Vif().feed(static_cast<const uint32_t*>(data), size_t{quadwords} * 4); }

void WalkChain(uint32_t first_tag, Delivery delivery_function = ToGifSink, bool tag_carries_codes = false) {
    uint32_t tag_address = first_tag;
    uint32_t returns[kReturnDepth];
    int depth = 0;
    for (int guard = 0; guard < 1 << 20; ++guard) {
        const uint64_t* tag = static_cast<const uint64_t*>(Resolve(tag_address));
        if (tag == nullptr) return;
        const uint32_t quadwords = tag[0] & 0xFFFF;
        const uint32_t id = (tag[0] >> 28) & 7;
        uint32_t address = static_cast<uint32_t>((tag[0] >> 32) & 0x7FFFFFFF);
        if ((tag[0] >> 63) != 0) address = SLY2_HOST_SCRATCHPAD_ADDRESS + (address & (SLY2_HOST_SCRATCHPAD_SIZE - 1));
        const uint32_t after_tag = tag_address + 16;
        if (delivery_function == ToVif && sly2::host::trace_vif())
            std::fprintf(stderr, "dma tag %#x: id %u, %u quadwords, address %#x\n", tag_address, id, quadwords, address);
        if (tag_carries_codes) Vif().feed(reinterpret_cast<const uint32_t*>(tag + 1), 2);  // the tag's VIFcodes (CHCR TTE)
        auto deliver = [&](uint32_t from) {
            if (quadwords == 0) return;
            const void* data = Resolve(from);
            if (data == nullptr) return;
            uint32_t count = quadwords;
            const size_t available = BytesInRegion(from) / 16;
            if (count > available) {  // a bad count or address in the game's tag: the host cannot read past its region
                static std::atomic<int> reported{0};
                if (reported++ < 8) {
                    std::fprintf(stderr, "[warn] DMA tag at %#x (id %u): %u quadwords from %#x, only %zu in its region\n",
                                 tag_address, id, quadwords, from, available);
                }
                count = static_cast<uint32_t>(available);
            }
            if (count != 0) delivery_function(data, count);
        };
        switch (id) {
            case 0:  // refe: the data at the address, then the chain ends
                deliver(address);
                return;
            case 1:  // cnt: the data after the tag, then the tag after the data
                deliver(after_tag);
                tag_address = after_tag + quadwords * 16;
                break;
            case 2:  // next: the data after the tag, then the tag at the address
                deliver(after_tag);
                tag_address = address;
                break;
            case 3:  // ref
            case 4:  // refs
                deliver(address);
                tag_address = after_tag;
                break;
            case 5:  // call: the data after the tag, then the chain continues at the address and returns after the data
                deliver(after_tag);
                if (depth < kReturnDepth) returns[depth++] = after_tag + quadwords * 16;
                tag_address = address;
                break;
            case 6:  // ret: the data after the tag, then the tag the last call left
                deliver(after_tag);
                if (depth == 0) return;
                tag_address = returns[--depth];
                break;
            default:  // end (7): the data after the tag, and the chain ends
                deliver(after_tag);
                return;
        }
    }
}

void GifHandler(void*, const Sly2DmaTransfer* transfer) {
    if ((transfer->control & 0xC) == 0x4) {  // chain mode
        if (g_sink != nullptr) WalkChain(transfer->tag_address);
    } else if (g_sink != nullptr && transfer->quadwords != 0) {  // normal mode: QWC quadwords at MADR
        const void* data = Resolve(transfer->address);
        if (data != nullptr) g_sink(g_sink_context, data, transfer->quadwords);
    }
    if (g_transfer_end != nullptr) g_transfer_end(g_transfer_end_context);
    g_gif_transfers++;
}

void VifHandler(void*, const Sly2DmaTransfer* transfer) {
    if ((transfer->control & 0xC) == 0x4) {
        WalkChain(transfer->tag_address, ToVif, (transfer->control & 0x40) != 0);
    } else if (transfer->quadwords != 0) {
        const void* data = Resolve(transfer->address);
        if (data != nullptr) ToVif(data, transfer->quadwords);
    }
    if (g_transfer_end != nullptr) g_transfer_end(g_transfer_end_context);
}

}  // namespace

extern "C" {

void sly2_host_dma_reset_regions(void) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    g_regions.clear();
    g_next = kFirstAddress;
    g_image_registered = false;
}

uint32_t sly2_host_dma_register_region(const void* base, size_t size) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    return RegisterLocked(reinterpret_cast<uintptr_t>(base), size);
}

void sly2_host_dma_register_image(void) {
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    RegisterImageLocked();
}

void* sly2_host_scratchpad(void) { return g_scratchpad; }

uint32_t sly2_host_dma_address(const void* pointer) {
    if (pointer == nullptr) return 0;
    const uintptr_t value = reinterpret_cast<uintptr_t>(pointer);
    const uintptr_t scratchpad = reinterpret_cast<uintptr_t>(g_scratchpad);
    if (value >= scratchpad && value < scratchpad + SLY2_HOST_SCRATCHPAD_SIZE) {
        return SLY2_HOST_SCRATCHPAD_ADDRESS + static_cast<uint32_t>(value - scratchpad);
    }
    std::lock_guard<std::recursive_mutex> lock(g_mutex);
    RegisterImageLocked();
    for (const Region& region : g_regions) {
        if (value >= region.base && value - region.base < region.size) {
            return region.address + static_cast<uint32_t>(value - region.base);
        }
    }
    if (value >= kConsoleRamFirst && value < kConsoleRamSize) {
        // A pointer made from a console address, not from host memory: the game adds an offset to a buffer it has not allocated yet (the movie
        // player's display thread names its finish tag that way). On the console that is main memory nobody has written; here it is zeros.
        static std::vector<uint8_t> console_ram;
        static uint32_t console_ram_address = 0;
        if (console_ram.empty()) {
            console_ram.assign(kConsoleRamSize, 0);
            console_ram_address = RegisterLocked(reinterpret_cast<uintptr_t>(console_ram.data()), console_ram.size());
            std::fprintf(stderr, "[warn] the DMA was given the console address %#llx: it reads zeros\n", static_cast<unsigned long long>(value));
        }
        return console_ram_address + static_cast<uint32_t>(value);
    }
    Trap("DMA address of the pointer", value);
}

void* sly2_host_dma_pointer(uint32_t address) { return Resolve(address); }

char* sly2_host_vu1_memory(void) { return reinterpret_cast<char*>(Vif().vu().data); }

void sly2_host_vif_set_interrupt(void (*interrupt)(void)) { g_vif_interrupt = interrupt; }

void sly2_host_gif_set_transfer_end(void (*done)(void*), void* context) {
    g_transfer_end = done;
    g_transfer_end_context = context;
}

void sly2_host_gif_attach(Sly2GifSink sink, void* context) {
    g_sink = sink;
    g_sink_context = context;
    sly2_host_dma_set_handler(2, sink != nullptr ? GifHandler : nullptr, nullptr);
    Vif().reset(VifToGif, nullptr);
    Vif().set_interrupt(RaiseVifInterrupt);
    sly2_host_dma_set_handler(1, sink != nullptr ? VifHandler : nullptr, nullptr);
}

int sly2_host_gif_transfers(void) { return g_gif_transfers.load(); }

}  // extern "C"

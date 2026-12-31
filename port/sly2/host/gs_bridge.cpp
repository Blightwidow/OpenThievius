// SPDX-License-Identifier: AGPL-3.0-or-later
// The GIF channel into the port's GS front end: see gs_bridge.h.

#include "gs_bridge.h"

#include <atomic>

#include "dma_address.h"
#include "kernel.h"
#include "mmio.h"

extern "C" {
// what the Sly 1 runtime's GIF parser (runtime/gs_stream.cpp) needs from its host
uint8_t* openrac_guest_base = nullptr;
int openrac_guest_raise_interrupt(uint32_t cause) {
    sly2_host_raise_intc(static_cast<int>(cause));
    return 1;
}
void openrac_guest_gif_stream_write_from(const void* source, size_t size, const char* origin);
void openrac_native_renderer_append_gif_stream(const void* data, size_t bytes, const char* origin);
}

namespace {
Sly2GsRenderer g_renderer = nullptr;
void* g_renderer_context = nullptr;
void (*g_finish)(void* context) = nullptr;
void (*g_hand_over)(void* context) = nullptr;
void* g_finish_context = nullptr;
std::atomic<uint64_t> g_quadwords{0};

// GS FINISH: a write of the FINISH register (0x61, through A+D) sets CSR bit 1 and, when IMR leaves it unmasked, raises the GS interrupt
// (INTC cause 0), which the game's handler turns into the semaphore SendDmaSyncGsFinish waits on. The parser the runtime brings from
// Sly 1 knows SIGNAL only, so the bridge follows the GIF tags itself, across runs (a tag's data may span several).
struct GifWalk {
    uint32_t data_quadwords = 0;  // of the current tag still to come
    bool packed_ad = false;       // the current tag is PACKED with the one descriptor A+D
    uint32_t descriptor_count = 0;
    uint64_t descriptors = 0;
    uint32_t loop_index = 0;      // quadword of the current PACKED loop
} g_walk;

constexpr uint32_t kGsCsr = 0x12001000;
constexpr uint32_t kGsImr = 0x12001010;
constexpr uint64_t kFinishRegister = 0x61;

// A FINISH found in the data is raised when the transfer has been read to its end, not at once: the game's waiter wakes on the
// interrupt and may reuse the chain's memory (BlendPrevFrame's packet is a local array), while the DMA still has to read the tag
// after the FINISH data. On the console the DMA has fetched that tag long before the GS finishes the primitive.
std::atomic<int> g_finish_pending{0};

void RaiseFinish() { g_finish_pending++; }

void RaiseFinishNow() {
    sly2_host_mmio_write64(kGsCsr, sly2_host_mmio_read64(kGsCsr) | 2);
    if ((sly2_host_mmio_read64(kGsImr) & 0x200) == 0) sly2_host_raise_intc(0);
}

// the VIF waits for this handler (it reads what VU1 left in its memory), so it runs now and not at the end of the transfer
void RaiseVif1Interrupt() { sly2_host_deliver_intc(5); }

void RaisePendingFinishes(void*) {
    if (g_finish_pending.load() > 0) {
        if (g_finish != nullptr) g_finish(g_finish_context);
    } else if (g_hand_over != nullptr) {
        g_hand_over(g_finish_context);
    }
    while (g_finish_pending.load() > 0) {
        --g_finish_pending;
        RaiseFinishNow();
    }
}

void WalkGifForFinish(const void* data, uint32_t quadwords) {
    const uint64_t* words = static_cast<const uint64_t*>(data);
    for (uint32_t quadword = 0; quadword < quadwords; ++quadword, words += 2) {
        if (g_walk.data_quadwords == 0) {  // a GIF tag
            const uint64_t low = words[0];
            const uint32_t nloop = low & 0x7FFF;
            const uint32_t format = (low >> 58) & 3;
            uint32_t registers = (low >> 60) & 0xF;
            if (registers == 0) registers = 16;
            g_walk.descriptors = words[1];
            g_walk.descriptor_count = registers;
            g_walk.loop_index = 0;
            g_walk.packed_ad = false;
            if (format == 0) {
                g_walk.data_quadwords = nloop * registers;
                g_walk.packed_ad = true;
            } else if (format == 1) {
                g_walk.data_quadwords = (nloop * registers + 1) / 2;
            } else {
                g_walk.data_quadwords = nloop;
            }
            continue;
        }
        if (g_walk.packed_ad) {
            const uint32_t slot = g_walk.loop_index % g_walk.descriptor_count;
            const uint64_t descriptor = (g_walk.descriptors >> (slot * 4)) & 0xF;
            if (descriptor == 0xE && (words[1] & 0xFF) == kFinishRegister) RaiseFinish();
            ++g_walk.loop_index;
        }
        --g_walk.data_quadwords;
    }
}

void Sink(void*, const void* data, uint32_t quadwords) {
    WalkGifForFinish(data, quadwords);
    g_quadwords += quadwords;
    openrac_guest_gif_stream_write_from(data, static_cast<size_t>(quadwords) * 16, "sly2");
}
}  // namespace

extern "C" {

// the parser's hook for a renderer
void openrac_native_renderer_append_gif_stream(const void* data, size_t bytes, const char* origin) {
    if (g_renderer != nullptr) g_renderer(g_renderer_context, data, bytes, origin);
}

void sly2_host_gs_connect(void) {
    // the parser reads and writes the GS page at guest address 0x12000000 + offset: the block's own page
    openrac_guest_base = reinterpret_cast<uint8_t*>(reinterpret_cast<uintptr_t>(sly2_host_mmio) - SLY2_HOST_MMIO_BASE);
    g_quadwords = 0;
    g_walk = GifWalk();
    g_finish_pending = 0;
    sly2_host_gif_set_transfer_end(RaisePendingFinishes, nullptr);
    sly2_host_vif_set_interrupt(RaiseVif1Interrupt);
    sly2_host_gif_attach(Sink, nullptr);
}

void sly2_host_gs_disconnect(void) {
    sly2_host_gif_attach(nullptr, nullptr);
    sly2_host_gif_set_transfer_end(nullptr, nullptr);
    sly2_host_vif_set_interrupt(nullptr);
}

void sly2_host_gs_set_renderer(Sly2GsRenderer renderer, void* context) {
    g_renderer = renderer;
    g_renderer_context = context;
}

void sly2_host_gs_set_finish(void (*finish)(void* context), void (*hand_over)(void* context), void* context) {
    g_finish = finish;
    g_hand_over = hand_over;
    g_finish_context = context;
}

uint64_t sly2_host_gs_quadwords(void) { return g_quadwords.load(); }

}  // extern "C"

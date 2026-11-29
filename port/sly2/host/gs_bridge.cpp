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
std::atomic<uint64_t> g_quadwords{0};

void Sink(void*, const void* data, uint32_t quadwords) {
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
    sly2_host_gif_attach(Sink, nullptr);
}

void sly2_host_gs_disconnect(void) { sly2_host_gif_attach(nullptr, nullptr); }

void sly2_host_gs_set_renderer(Sly2GsRenderer renderer, void* context) {
    g_renderer = renderer;
    g_renderer_context = context;
}

uint64_t sly2_host_gs_quadwords(void) { return g_quadwords.load(); }

}  // extern "C"

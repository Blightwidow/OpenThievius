# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds a test program that runs the game's own DMA code, the host's GIF channel and a hidden window with the direct renderer.

Shared by the checks that draw: the game's DMAS builds a chain, the host device walks it, the port's GS front end decodes the
packets and the direct renderer draws them into an OpenGL frame that the program reads back. The host build itself (staging, the
link, traps) is port/tools/sly2_host_build.py; this module adds the test programs' prelude and unit lists.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))

from sly2_host_build import GS_DATA_ALIASES, HEAP_DEFINES, HOST, HOST_MODULES, TABLES, UNITS, available, build_program, make_build_directory  # noqa: E402,F401

# What the program needs that the decompilation does not carry yet or another subsystem provides, and the GIF packet helpers.
PROGRAM_PRELUDE = r"""
#include <new>
#include "dmas.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <chrono>
#include <cstdlib>
#include <string>
#include <thread>
#include <vector>
#include "dma_address.h"
#include "gs_bridge.h"
#include "mmio.h"
#include "openrac/native_gs.h"
#include "display_window.h"
#include "renderer/renderer.h"

extern "C" {
char D_002CE488[64];
int g_2de59c, g_2de598, g_2de594, g_2de5a0, g_pdmachanVif0;
void func_00236960(const char *) {}
void *PvAllocCopyImpl(void *, int, void *, int) { return nullptr; }
void *CreateSlotheapSwAlign(void *, int, int, int) { return nullptr; }
char g_2dd590[64];
int g_cinitSlotheapPair, g_cinitSlotheapVarb, g_cinitSlotheapFrame, g_cinitSlotheapProc, g_cinitSlotheapSidebag, g_cinitSlotheapMethod;
int g_slotheapPair, g_slotheapVarb, g_slotheapFrame, g_slotheapProc, g_slotheapSidebag, g_slotheapMethod;
void CopyQuadwords_157660(void *destination, void *source, int quadwords) { memcpy(destination, source, quadwords * 16); }
int sceDmaReset(int) { return 0; }
int sceGsResetPath() { return 0; }
void *sceDmaGetChan(unsigned index);
}
void *AllocateBackMemory(void *, int) { return nullptr; }
extern "C" {
void AllocStatic__4DMASiP2QW(void *, int, void *);
void AddDmaCnt__4DMAS(void *);
void AppendPacketQuadwords(void *, int, void *);
void AddDmaEndTag(void *);
void DetachPacketBuffer(void *, unsigned *, void **);
void _SendDmaChain(void *channel, void *tag);
}

// the Sly 1 hooks the texture pool offers (live image records) and the adapter sdl_renderer.cpp gives for a multisampled target:
// stand-ins that say there is nothing
extern "C" void sly1_native_trace_texture_lookup(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) {}
struct NativeSlyTextureRecords;
extern "C" int sly1_native_get_texture_records(uint32_t, uint32_t, uint32_t, NativeSlyTextureRecords *) { return 0; }
namespace openrac::renderer { unsigned readable(const RenderTarget &target) { return target.framebuffer; } }

// a GIF packet in the packed A+D format: a tag, then one data and one register address per quadword
static void Packet(std::vector<uint64_t> &out, const std::vector<std::pair<uint64_t, uint64_t>> &writes) {
    out.push_back(writes.size() | (1ull << 15) | (1ull << 60));  // NLOOP, EOP, FLG 0 (packed), NREG 1
    out.push_back(0xE);                                           // register A+D
    for (auto &write : writes) { out.push_back(write.first); out.push_back(write.second); }
}

// z is the depth the chip keeps (24 bits, bigger is nearer)
static uint64_t Xyz(int x, int y, uint32_t z = 0x800000) { return uint64_t(x) | (uint64_t(y) << 16) | (uint64_t(z) << 32); }
"""


GS_STARTUP_MODULES = HOST_MODULES + tuple((name, HOST) for name in ("heap", "gs_services", "sdk_services", "varargs", "display_driver", "gifs_virtual", "ps2_float_c"))

# What the game's own StartupGs needs to run (tests/test_sly2_startup_gs.py), and the game's frame loop on top of it
GS_STARTUP_UNITS = UNITS + [
    "gs/BlendDisplayOnBufferMismatch_file.cpp", "sdk/sceGsResetGraph.c", "sdk/fun_002405f0.c", "sdk/sceGsSetDefDBuff.c",
    "sdk/sceGszbufaddr.c", "sdk/sceGsSetDefDrawEnv.c", "sdk/sceGsSetDefClear.c", "sdk/sceGsSetDefDispEnv.cpp",
    "sdk/sceGsPutDispEnv.cpp", "sdk/sceGsPutDrawEnv.cpp", "sdk/sceGsSetHalfOffset.c", "sdk/sceGsSwapDBuff.cpp",
    "rwm/NewSema_file.cpp", "gifs/__4GIFS_file.cpp", "vifs/__4VIFS_file.cpp", "sdk/fun_00236960.cpp", "sdk/sceDmaReset.cpp",
    "sdk/fun_002417f0.cpp", "sdk/memclr.cpp", "sdk/sceDmaPutEnv.cpp",
]
GS_STARTUP_TABLES = TABLES + ("unsigned int D_002C66F0[8]",)  # the GS mode state sceGsResetGraph fills, as staged

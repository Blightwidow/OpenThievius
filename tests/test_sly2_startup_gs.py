# SPDX-License-Identifier: AGPL-3.0-or-later
"""The game's own StartupGs, run on the host: the display and draw environments and the clear packets it builds.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp), clang and SDL3 (pkg-config). StartupGs resets the graphics
path (sceGsResetGraph), has sceGsSetDefDBuff lay out the display and draw environments, edits the display environments' PMODE, builds the
clear packets of each frame buffer with the game's GIFS (BuildClearGifs, BuildFbaGif) and the draw environments' packets, makes its
semaphores and enables the vertical blank interrupt. sceGsSetDefDispEnv and sceGsSetDefClear are still retail assembly in sly2-decomp:
staging uses the decomposition team's near-miss drafts of them (port/tools/stage_sly2.py, HOST_DRAFT_UNITS), so the register values
this test reads out of the environments are the drafts', not yet verified against retail.
"""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sly2_window_build as build_tools  # noqa: E402

PROGRAM = build_tools.GS_DATA_ALIASES + r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "display_driver.h"
#include "dma_address.h"
#include "gs_bridge.h"
#include "kernel.h"
#include "mmio.h"
#include "openrac/native_gs.h"
#include "renderer/renderer.h"
#include "sly2_host_mmio.h"

extern "C" void sly1_native_trace_texture_lookup(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) {}
struct NativeSlyTextureRecords;
extern "C" int sly1_native_get_texture_records(uint32_t, uint32_t, uint32_t, NativeSlyTextureRecords *) { return 0; }
namespace openrac::renderer { unsigned readable(const RenderTarget &target) { return target.framebuffer; } }

extern "C" {
extern unsigned char B_002DEBD0[], B_002DECC0[], g_dbuff[], g_aqwClearScreenGifs[], g_aqwClearFrameGifs[], g_gifsClearDepth[], g_aqwClearColorGifs[], g_aqwFbaOnGif[], g_aqwFbaOffGif[], g_aqwDrawEnvGifs[],
    g_aqwDrawEnvVif[], B_002DF880[], B_002DF940[], B_002DF9C0[], B_002DFA80[];
extern unsigned int D_002C66F0[8];
void InitDmaChannels(void);
}
void StartupGs(void);

static void Words(const char *name, const void *data, int count) {
    printf("%s", name);
    const uint64_t *words = static_cast<const uint64_t *>(data);
    for (int index = 0; index < count; index++) printf(" %llx", (unsigned long long)words[index]);
    printf("\n");
}

int main() {
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    openrac_guest_gs_reset();
    sly2_host_gs_connect();
    sly2_host_mmio_start();
    sly2::host::DisplayDriver driver;  // the GS's vertical blank, which StartupGs waits for once (SyncVBlank)
    driver.start();
    sly2_host_set_stack_registrar(sly2_host_dma_register_region);  // the game's chains name locals (ClearFrameBuffers)
    sly2_host_adopt_main_thread(SLY2_HOST_DEFAULT_MAIN_PRIORITY);
    InitDmaChannels();  // the game runs it before StartupGs (D_002BFCE0): the DMA channels the GS code sends on
    StartupGs();
    printf("returned\n");
    printf("vblanks %d\n", int(driver.vblanks() > 0));
    printf("mode %d %d %d %d\n", int16_t(D_002C66F0[0]), int16_t(D_002C66F0[0] >> 16), int16_t(D_002C66F0[1]), int16_t(D_002C66F0[1] >> 16));
    Words("disp0", g_dbuff, 5);
    Words("disp1", g_dbuff + 0x28, 5);
    Words("clear_gifs", g_aqwClearScreenGifs, 8);
    Words("draw0", g_dbuff + 0x60, 16);   // sceGsSetDefDBuff's first draw environment: a register value and its address, eight times
    Words("draw_a", B_002DEBD0, 20);          // the two draw environments the game's chains name (BlastAqwGifsBothFrames), after
    Words("draw_b", B_002DECC0, 20);          // sceGsSetHalfOffset and the swap
    driver.stop();
    sly2_host_mmio_stop();
    return 0;
}
"""


@unittest.skipUnless(build_tools.available(), "needs a sly2-decomp checkout, clang and SDL3 (pkg-config)")
class StartupGsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = build_tools.make_build_directory()
        cls.binary = build_tools.build_program(PROGRAM, cls.build, "startup_gs", units=build_tools.GS_STARTUP_UNITS,
                                               tables=build_tools.GS_STARTUP_TABLES, host_modules=build_tools.GS_STARTUP_MODULES,
                                               stubs=True, defined_by_program=build_tools.HEAP_DEFINES)
        done = subprocess.run([str(cls.binary)], capture_output=True, text=True, timeout=60)
        cls.output = done.stdout
        cls.returncode = done.returncode
        cls.error = done.stderr

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def values(self, name):
        for line in self.output.splitlines():
            if line.startswith(name + " "):
                return [int(word, 16) for word in line.split()[1:]]
        self.fail("no line %s in the output:\n%s\n%s" % (name, self.output, self.error[-500:]))

    def test_it_runs_to_the_end_and_waits_for_a_vertical_blank(self):
        self.assertEqual(self.returncode, 0, self.error[-500:])
        self.assertIn("returned", self.output)
        self.assertIn("vblanks 1", self.output)

    def test_sceGsResetGraph_records_the_mode_it_was_given(self):
        # sceGsResetGraph(0, 1, 2, 1): interlaced, video mode 2, frame mode; the console's revision register reads 0 on the host
        self.assertEqual(self.output.splitlines()[2], "mode 1 2 1 0")

    def test_the_display_environments_name_a_512_wide_buffer_each(self):
        first, second = self.values("disp0"), self.values("disp1")
        # DISPFB: bits 0-8 the buffer's page (8 KiB), 9-14 its width in 64 pixel units, 15-19 the pixel format (0, 32 bit)
        self.assertEqual((first[2] & 0x1FF, (first[2] >> 9) & 0x3F, (first[2] >> 15) & 0x1F), (0, 8, 0))
        # the second buffer follows the first: 512 x 224 pixels of 4 bytes are 56 pages
        self.assertEqual((second[2] & 0x1FF, (second[2] >> 9) & 0x3F, (second[2] >> 15) & 0x1F), (56, 8, 0))

    def test_StartupGs_edits_each_display_environments_PMODE(self):
        for name in ("disp0", "disp1"):
            pmode = self.values(name)[0]
            self.assertEqual((pmode & 1, (pmode >> 8) & 0xFF, pmode & 0x20), (0, 0x80, 0x20), name)

    def test_the_display_registers_make_an_interlaced_ntsc_picture_of_512_by_448(self):
        for name in ("disp0", "disp1"):
            smode2, display = self.values(name)[1], self.values(name)[3]
            self.assertEqual(smode2 & 3, 3)  # interlaced, frame mode
            x, y = display & 0xFFF, (display >> 12) & 0x7FF
            magnification = ((display >> 23) & 0xF) + 1
            width, height = ((display >> 32) & 0xFFF) + 1, ((display >> 44) & 0x7FF) + 1
            self.assertEqual((x, y), (0x27C, 0x32))  # where an NTSC picture starts on the television
            self.assertEqual(width, 512 * magnification)  # each pixel is `magnification` clocks wide
            self.assertEqual(width, 2560)  # across the television's whole line
            self.assertEqual(height, 448)  # two fields of 224 lines

    def test_the_clear_packet_of_a_frame_buffer_is_a_sprite_the_game_built_with_its_own_GIFS(self):
        tag, registers, *writes = self.values("clear_gifs")
        self.assertEqual(tag & 0x7FFF, 0x24)  # NLOOP: the packet's register writes
        self.assertEqual((tag >> 15) & 1, 1)  # EOP
        self.assertEqual((tag >> 47) & 0x7FF, 6)  # PRIM: a sprite
        self.assertEqual((tag >> 60) & 0xF, 1)  # one register per loop,
        self.assertEqual(registers, 0xE)  # which is A+D (a data word and a register address each)
        # the writes BuildClearGifs lists first: RGBAQ (alpha 0x80, black), TEST_1 (depth test always), ALPHA_1 (Cs - Cd) * As + Cd
        self.assertEqual(writes[:6], [0x80000000, 0x01, 0x30000, 0x47, 0x44, 0x42])


if __name__ == "__main__":
    unittest.main()

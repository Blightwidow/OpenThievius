# SPDX-License-Identifier: AGPL-3.0-or-later
"""The game's own DMA and GS setup code, built from the staged decompilation, run against the host register model.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. sceDmaReset, sceDmaPutEnv,
sceDmaGetChan and sceGsPutDispEnv are the game's SDK code: they read and write the console's registers at fixed addresses,
which staging rewrites to the host block (port/sly2/host/include/sly2_host_mmio.h) that port/sly2/host/mmio.cpp drives.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
sys.path.insert(0, str(ROOT / "port" / "tools"))

import link_report  # noqa: E402
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

UNITS = ["sdk/sceDmaReset.cpp", "sdk/sceDmaGetChan.cpp", "sdk/sceDmaPutEnv.cpp", "sdk/sceGsPutDispEnv.cpp"]

PROGRAM = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <chrono>
#include <thread>
#include "mmio.h"

extern "C" {
// data the decompilation does not carry yet (the SDK's lookup tables and one environment copy): stand-ins that make every
// channel exist and every table entry 0, which is all these scenarios need
extern const int D_002AB380[10] = {1, 1, 1, 1, 1, 1, 1, 1, 1, 1};
unsigned char RO_002AB3A8[16], RO_002AB3B8[16], RO_002AB3C8[16];
char B_00450280[0x14];
int sceDmaReset(int);
void *sceDmaGetChan(unsigned);
struct DispEnv { uint64_t pmode, smode2, dispfb, display, bgcolor; };
void sceGsPutDispEnv(DispEnv *);
void memclr(void *destination, int size) { memset(destination, 0, size); }
struct Mode { unsigned char unknown[6]; short interlace; };
static Mode g_mode;
Mode *func_002405F0() { return &g_mode; }
}

static Sly2DmaTransfer g_seen;
static int g_handled = 0;
static void Handler(void *, const Sly2DmaTransfer *transfer) { g_seen = *transfer; g_handled++; }

static bool WaitUntilClear(volatile uint32_t *control) {
    for (int attempt = 0; attempt < 2000; attempt++) {
        if ((*control & 0x100) == 0) return true;
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    return false;
}

int main(int, char **argv) {
    const char *scenario = argv[1];
    sly2_host_mmio_reset();
    if (!strcmp(scenario, "reset")) {
        printf("first reset returned %d\n", sceDmaReset(1));
        printf("enabled now %u\n", sly2_host_mmio_read32(0x1000E000) & 1);
        printf("second reset returned %d\n", sceDmaReset(0));
        printf("status mask kept %x\n", sly2_host_mmio_read32(0x1000E010));
    } else if (!strcmp(scenario, "channels")) {
        const uint32_t expected[10] = {0x10008000, 0x10009000, 0x1000A000, 0x1000B000, 0x1000B400, 0x1000C000, 0x1000C400, 0x1000C800, 0x1000D000, 0x1000D400};
        int right = 0;
        for (int channel = 0; channel < 10; channel++) {
            right += sceDmaGetChan(channel) == SLY2_MMIO(expected[channel]);
        }
        printf("channels %d, beyond %p\n", right, sceDmaGetChan(10));
    } else if (!strcmp(scenario, "gif_transfer")) {
        sly2_host_mmio_start();
        sly2_host_dma_set_handler(2, Handler, nullptr);
        volatile uint32_t *channel = (volatile uint32_t *)sceDmaGetChan(2);
        channel[0x10 / 4] = 0x01234560;  // MADR
        channel[0x20 / 4] = 7;           // QWC
        channel[0x30 / 4] = 0x00ABCDE0;  // TADR
        channel[0x00 / 4] = 0x105;       // CHCR: STR, chain mode, from memory
        printf("finished %d\n", WaitUntilClear(&channel[0]));
        printf("handled %d channel %d control %x madr %x qwc %u tadr %x\n", g_handled, g_seen.channel, g_seen.control, g_seen.address,
               g_seen.quadwords, g_seen.tag_address);
        printf("status %x transfers %d\n", sly2_host_mmio_read32(0x1000E010) & 0x3FF, sly2_host_dma_transfers(2));
        sly2_host_mmio_stop();
    } else if (!strcmp(scenario, "disp_env")) {
        DispEnv env = {1, 2, 3, 4, 5};
        g_mode.interlace = 0;
        sceGsPutDispEnv(&env);
        printf("non-interlaced: pmode %llx smode2 %llx dispfb %llx display %llx bgcolor %llx\n",
               (unsigned long long)sly2_host_mmio_read64(0x12000000), (unsigned long long)sly2_host_mmio_read64(0x12000020),
               (unsigned long long)sly2_host_mmio_read64(0x12000090), (unsigned long long)sly2_host_mmio_read64(0x120000A0),
               (unsigned long long)sly2_host_mmio_read64(0x120000E0));
        g_mode.interlace = 1;
        DispEnv again = {6, 7, 8, 9, 10};
        sceGsPutDispEnv(&again);
        printf("interlaced: pmode %llx dispfb %llx display %llx bgcolor %llx\n", (unsigned long long)sly2_host_mmio_read64(0x12000000),
               (unsigned long long)sly2_host_mmio_read64(0x12000070), (unsigned long long)sly2_host_mmio_read64(0x12000080),
               (unsigned long long)sly2_host_mmio_read64(0x120000C0));
    }
    return 0;
}
"""

EXPECTED = {
    "reset": ["first reset returned 0", "enabled now 1", "second reset returned 1", "status mask kept 0"],
    "channels": ["channels 10, beyond 0x0"],
    "gif_transfer": ["finished 1", "handled 1 channel 2 control 105 madr 1234560 qwc 7 tadr abcde0", "status 4 transfers 1"],
    "disp_env": ["non-interlaced: pmode 1 smode2 2 dispfb 3 display 4 bgcolor 5",
                 "interlaced: pmode 6 dispfb 8 display 9 bgcolor a"],
}


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


def channel_table_unit(staged):
    """A unit of just the table of the DMA channels' register blocks, as staging wrote it into the SDK's data file."""
    for path in sorted((staged / "src" / "data").glob("*.cpp")):
        lines = [line for line in path.read_text().splitlines() if line.startswith("DMACHANNEL *g_apdmachanRegisters[")]
        if lines:
            return '#include "types.h"\n#include "dmachannel.h"\n#include "sly2_host_mmio.h"\n' + "\n".join(lines) + "\n"
    return None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang"),
                     "needs a sly2-decomp checkout and clang")
class MmioGameCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST),
                                             sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        report = stage_sly2.stage(source, cls.build / "stage", classified)
        staged = Path(report["staged_root"])
        mini = cls.build / "mini"
        (mini / "src").mkdir(parents=True)
        os.symlink(staged / "include", mini / "include")
        table = channel_table_unit(staged)
        assert table is not None, "staging did not write the DMA channel table"
        (mini / "src" / "data").mkdir()
        (mini / "src" / "data" / "dma_channels.cpp").write_text(table)
        for unit in UNITS:
            (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(staged / "src" / unit, mini / "src" / unit)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        result = link_report.analyse(empty, mini, cls.build / "objects", set())
        assert not result["failed"], result["failed"]
        link_report.write_aliases(str(cls.build / "aliases.c"), result)
        (cls.build / "program.cpp").write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(HOST), "-I", str(HOST / "include")]
        steps = [["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
                 ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")]]
        for name in ("mmio", "kernel", "dma_address", "vif1", "vu1", "trap"):
            steps.append(["clang++", "-std=c++20", "-w", "-c", *include, str(HOST / (name + ".cpp")), "-o", str(cls.build / (name + ".o"))])
        for step in steps:
            done = subprocess.run(step, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in (cls.build / "objects").rglob("*.o"))
        done = subprocess.run(["clang++", *objects, *(str(cls.build / name) for name in ("aliases.o", "program.o", "mmio.o", "kernel.o", "dma_address.o", "vif1.o", "vu1.o", "trap.o")),
                               "-o", str(cls.build / "game_mmio")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.build / "game_mmio"), name], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_the_games_dma_reset_runs_on_the_host_registers(self):
        self.assertEqual(self.run_scenario("reset"), EXPECTED["reset"])

    def test_the_games_channel_handles_point_into_the_host_block(self):
        self.assertEqual(self.run_scenario("channels"), EXPECTED["channels"])

    def test_a_transfer_the_game_starts_is_run_and_finished_by_the_device(self):
        self.assertEqual(self.run_scenario("gif_transfer"), EXPECTED["gif_transfer"])

    def test_the_games_display_environment_reaches_the_gs_registers(self):
        self.assertEqual(self.run_scenario("disp_env"), EXPECTED["disp_env"])


if __name__ == "__main__":
    unittest.main()

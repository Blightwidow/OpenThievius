# SPDX-License-Identifier: AGPL-3.0-or-later
"""The game's own frame swap, built from the staged decompilation, waiting on the host display driver's vertical blank.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. The game's VBlankS_Interrupt, SyncVBlank and
SwapGsBuffers run on the guest thread of the host kernel model; the driver ticks at the display rate, toggles the field bit of the
GS status register the game reads, raises INTC cause 2 and notices the display buffers change when the game swaps them.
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

UNITS = ["gs/BlendDisplayOnBufferMismatch_file.cpp", "sdk/sceGsPutDispEnv.cpp", "sdk/sceGsPutDrawEnv.cpp", "sdk/sceGsSetHalfOffset.c",
         "sdk/sceGsSwapDBuff.cpp", "rwm/NewSema_file.cpp", "sdk/fun_002405f0.c"]

PROGRAM = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <chrono>
#include <thread>
#include "display_driver.h"
#include "kernel.h"
#include "mmio.h"

extern "C" {
extern char g_dbuff[], g_idSemaVBlank[], g_critsectGsSwap[], g_2dedb0[], g_fVBlankWaiting[], D_002BE594[];
int NewSema(int initial, int maximum);
}
int VBlankS_Interrupt(int);       // C++ linkage in the game's file
void SwapGsBuffers(void);
struct CRITSECT;
void InitCritSect(CRITSECT *);

int main(int, char **argv) {
    const char *scenario = argv[1];
    sly2_host_mmio_reset();
    sly2_host_mmio_start();  // sceGsPutDrawEnv starts a GIF transfer; the device finishes it
    sly2_host_adopt_main_thread(SLY2_HOST_DEFAULT_MAIN_PRIORITY);
    // what StartupGs does before the first frame: the display environments (retail's sceGsSetDefDBuff fills them), the semaphore the
    // vertical blank signals, the handler
    *(uint64_t *)(g_dbuff + 0x10) = 0x0000000000000000ull;   // environment 0: DISPFB at framebuffer page 0
    *(uint64_t *)(g_dbuff + 0x28 + 0x10) = 0x0000000000000070ull;  // environment 1: another page
    InitCritSect((CRITSECT *)g_critsectGsSwap);
    *(int *)g_idSemaVBlank = NewSema(0, 1);
    AddIntcHandler(2, VBlankS_Interrupt, 0);
    EnableIntc(2);

    sly2::host::DisplayDriver driver({}, 240.0);  // fast, so the scenarios are short
    driver.start();
    if (!strcmp(scenario, "swaps")) {
        auto begin = std::chrono::steady_clock::now();
        for (int swap = 0; swap < 4; swap++) SwapGsBuffers();
        double milliseconds = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - begin).count();
        printf("frame counter %d\n", *(int *)g_2dedb0);
        printf("waited for the vertical blank %d (took at least 3 ticks: %d)\n", driver.vblanks() >= 4, milliseconds >= 3 * 1000.0 / 240.0);
        printf("dispfb now %llx\n", (unsigned long long)sly2_host_mmio_read64(0x12000090));
        for (int attempt = 0; attempt < 20 && driver.presented() < 1; attempt++) driver.pump(std::chrono::milliseconds(10));
        printf("flips seen %d shown %d\n", driver.flips() >= 3, driver.presented() >= 1);
    } else if (!strcmp(scenario, "field")) {
        int toggles = 0;
        unsigned last = (sly2_host_mmio_read32(0x12001000) >> 13) & 1;
        for (int attempt = 0; attempt < 400 && toggles < 4; attempt++) {
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
            unsigned now = (sly2_host_mmio_read32(0x12001000) >> 13) & 1;
            if (now != last) { toggles++; last = now; }
        }
        printf("field toggled %d times, vsync flag %u\n", toggles, (sly2_host_mmio_read32(0x12001000) >> 3) & 1);
    } else if (!strcmp(scenario, "no_swap")) {
        for (int attempt = 0; attempt < 6; attempt++) driver.pump(std::chrono::milliseconds(10));
        printf("flips %llu shown %llu vblanks seen %d\n", (unsigned long long)driver.flips(), (unsigned long long)driver.presented(), driver.vblanks() >= 3);
    }
    driver.stop();
    sly2_host_mmio_stop();
    return 0;
}
"""

EXPECTED = {
    "field": ["field toggled 4 times, vsync flag 1"],
    "no_swap": ["flips 0 shown 0 vblanks seen 1"],
}


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


def retail_table_line(staged, prefix):
    """The line of the SDK's data file (as staged) that defines the table named by `prefix`."""
    for path in sorted((staged / "src" / "data").glob("*.cpp")):
        for line in path.read_text().splitlines():
            if line.startswith(prefix):
                return line
    return None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang"),
                     "needs a sly2-decomp checkout and clang")
class DisplayDriverTest(unittest.TestCase):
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
        (mini / "src" / "data").mkdir(parents=True)
        os.symlink(staged / "include", mini / "include")
        mode_line = retail_table_line(staged, "unsigned int D_002C66F0[8]")
        assert mode_line is not None, "the GS mode table is not in the staged data"
        (mini / "src" / "data" / "gs_mode.cpp").write_text(mode_line + "\n")
        for unit in UNITS:
            (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(staged / "src" / unit, mini / "src" / unit)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        result = link_report.analyse(empty, mini, cls.build / "objects", set())
        assert not result["failed"], result["failed"]
        link_report.write_aliases(str(cls.build / "aliases.c"), result)
        # what the rest of the game and the host services do not provide: traps for functions, zero-filled stand-ins for data
        result["missing"] = [row for row in result["missing"] if not row["symbol"].startswith("sly2_host_")]
        link_report.write_stubs(str(cls.build / "stubs.c"), result, placeholders=True)
        (cls.build / "program.cpp").write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(HOST), "-I", str(HOST / "include")]
        jobs = [["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
                ["clang", "-c", "-w", "-x", "c", str(cls.build / "stubs.c"), "-o", str(cls.build / "stubs.o")],
                ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")]]
        names = ["aliases.o", "stubs.o", "program.o"]
        for name in ("mmio", "kernel", "trap", "gs_services", "display_driver", "dma_address", "vif1", "vu1"):
            jobs.append(["clang++", "-std=c++20", "-w", "-c", *include, str(HOST / (name + ".cpp")), "-o", str(cls.build / (name + ".o"))])
            names.append(name + ".o")
        for job in jobs:
            done = subprocess.run(job, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in (cls.build / "objects").rglob("*.o"))
        done = subprocess.run(["clang++", *objects, *(str(cls.build / name) for name in names), "-o", str(cls.build / "game_display")],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.build / "game_display"), name], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_the_games_frame_swap_waits_for_the_vertical_blank_and_the_driver_sees_the_flip(self):
        lines = self.run_scenario("swaps")
        self.assertEqual(lines[0], "frame counter 4")
        self.assertEqual(lines[1], "waited for the vertical blank 1 (took at least 3 ticks: 1)")
        self.assertTrue(lines[2].startswith("dispfb now "))
        self.assertEqual(lines[3], "flips seen 1 shown 1")

    def test_the_field_bit_the_game_reads_toggles_each_tick(self):
        self.assertEqual(self.run_scenario("field"), EXPECTED["field"])

    def test_with_no_swap_no_frame_is_shown(self):
        self.assertEqual(self.run_scenario("no_swap"), EXPECTED["no_swap"])


if __name__ == "__main__":
    unittest.main()

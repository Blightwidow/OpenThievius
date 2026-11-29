# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host register model (port/sly2/host/mmio.cpp, include/sly2_host_mmio.h)."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#include <chrono>
#include <thread>
#include "mmio.h"
#include "gs_services.h"

static bool WaitUntilClear(uint32_t address) {
    for (int attempt = 0; attempt < 2000; attempt++) {
        if ((sly2_host_mmio_read32(address) & 0x100) == 0) return true;
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    return false;
}
static int g_handled = 0;
static void Handler(void *, const Sly2DmaTransfer *) { g_handled++; }

int main(int, char **argv) {
    const char *scenario = argv[1];
    sly2_host_mmio_reset();
    if (!strcmp(scenario, "constants")) {
        printf("%p %d\n", (void *)SLY2_MMIO(0x10008000), (int)((char *)SLY2_MMIO(0x1000A000) - (char *)SLY2_MMIO(0x10008000)));
        printf("gs status revision %llx\n", (unsigned long long)(sly2_host_mmio_read64(0x12001000) >> 16 & 0xFF));
    } else if (!strcmp(scenario, "no_handler")) {
        sly2_host_mmio_start();
        sly2_host_mmio_start();  // a second start does nothing
        sly2_host_mmio_write32(0x1000B000, 0x100);  // from-IPU channel
        printf("finished %d transfers %d status %x\n", WaitUntilClear(0x1000B000), sly2_host_dma_transfers(3),
               sly2_host_mmio_read32(0x1000E010));
        sly2_host_mmio_stop();
        sly2_host_mmio_stop();
    } else if (!strcmp(scenario, "sync_path")) {
        printf("idle: mode 0 %d mode 1 %d\n", sceGsSyncPath(0, 0), sceGsSyncPath(1, 0));
        sly2_host_mmio_write32(0x1000A000, 0x100);  // a transfer nothing finishes
        printf("busy: mode 1 %d, timeout %d\n", sceGsSyncPath(1, 0), sceGsSyncPath(0, 5));
        sly2_host_mmio_start();
        printf("device running: %d\n", sceGsSyncPath(0, 0));
        sly2_host_mmio_stop();
        sceGsResetPath();
    } else if (!strcmp(scenario, "handlers")) {
        sly2_host_dma_set_handler(2, Handler, nullptr);
        sly2_host_dma_set_handler(10, Handler, nullptr);   // no such channel: ignored
        sly2_host_dma_set_handler(-1, Handler, nullptr);
        sly2_host_mmio_start();
        sly2_host_mmio_write32(0x1000A000, 0x100);
        sly2_host_mmio_write32(0x10009000, 0x100);        // VIF1 has none
        WaitUntilClear(0x1000A000);
        WaitUntilClear(0x10009000);
        printf("handled %d, gif %d vif1 %d, status %x\n", g_handled, sly2_host_dma_transfers(2), sly2_host_dma_transfers(1),
               sly2_host_mmio_read32(0x1000E010));
        sly2_host_mmio_stop();
        sly2_host_mmio_reset();
        printf("after reset: transfers %d status %x\n", sly2_host_dma_transfers(2), sly2_host_mmio_read32(0x1000E010));
    }
    return 0;
}
"""

EXPECTED = {
    "sync_path": "idle: mode 0 0 mode 1 0\nbusy: mode 1 -1, timeout -1\ndevice running: 0",
    "no_handler": "finished 1 transfers 1 status 8",
    "handlers": "handled 1, gif 1 vif1 1, status 6\nafter reset: transfers 0 status 0",
}


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class MmioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        (cls.build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-Wno-everything", "-I", str(HOST), "-I", str(HOST / "include"),
                   str(cls.build / "program.cpp"), str(HOST / "mmio.cpp"), str(HOST / "kernel.cpp"), str(HOST / "gs_services.cpp"), "-o", str(cls.build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        result = subprocess.run([str(self.build / "program"), name], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_a_register_address_is_the_same_offset_in_the_block(self):
        lines = self.run_scenario("constants").splitlines()
        self.assertTrue(lines[0].endswith(" 8192"), lines[0])

    def test_a_transfer_with_no_handler_finishes_and_a_second_start_does_nothing(self):
        self.assertEqual(self.run_scenario("no_handler"), EXPECTED["no_handler"])

    def test_the_gs_path_sync_waits_for_the_gif_channel_and_times_out(self):
        self.assertEqual(self.run_scenario("sync_path"), EXPECTED["sync_path"])

    def test_handlers_belong_to_their_channel_and_reset_clears_the_state(self):
        self.assertEqual(self.run_scenario("handlers"), EXPECTED["handlers"])


if __name__ == "__main__":
    unittest.main()

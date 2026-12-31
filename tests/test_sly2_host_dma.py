# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host DMA address space and GIF chain walk (port/sly2/host/dma_address.cpp)."""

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
#include <vector>
#include "dma_address.h"
#include "mmio.h"
#include "trap.h"

static std::vector<std::vector<uint8_t>> g_runs;
static void Sink(void *, const void *data, uint32_t quadwords) {
    g_runs.emplace_back(static_cast<const uint8_t *>(data), static_cast<const uint8_t *>(data) + quadwords * 16);
}
static void Trapped(const char *what) { printf("trap: %s\n", what); fflush(stdout); }

static uint64_t Tag(uint32_t quadwords, uint32_t id, uint32_t address, bool scratchpad = false) {
    return quadwords | (uint64_t(id) << 28) | (uint64_t(address) << 32) | (uint64_t(scratchpad) << 63);
}

static void Start(uint32_t tag_address) {
    uint32_t chcr = 0x105;
    sly2_host_mmio_write32(0x1000A030, tag_address);
    sly2_host_mmio_write32(0x1000A020, 0);
    sly2_host_mmio_write32(0x1000A000, chcr);
    for (int attempt = 0; attempt < 2000 && (sly2_host_mmio_read32(0x1000A000) & 0x100); attempt++)
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
}

static void StartVif1(uint32_t tag_address) {
    sly2_host_mmio_write32(0x10009030, tag_address);
    sly2_host_mmio_write32(0x10009020, 0);
    sly2_host_mmio_write32(0x10009000, 0x105);
    for (int attempt = 0; attempt < 2000 && (sly2_host_mmio_read32(0x10009000) & 0x100); attempt++)
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
}

static void Print() {
    for (auto &run : g_runs) { for (uint8_t byte : run) printf("%02x", byte); printf(" "); }
    printf("(%zu runs, %d transfers)\n", g_runs.size(), sly2_host_gif_transfers());
}

alignas(16) static uint64_t g_buffer[256];
alignas(16) static uint64_t g_other[64];
static uint8_t g_far[64];

int main(int, char **argv) {
    const char *scenario = argv[1];
    sly2_host_set_trap_handler(Trapped);
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    uint32_t base = sly2_host_dma_register_region(g_buffer, sizeof g_buffer);
    uint32_t other = sly2_host_dma_register_region(g_other, sizeof g_other);
    if (!strcmp(scenario, "translation")) {
        printf("first %x, aligned %d, other beyond first %d\n", base, base % 0x10000 == 0, other >= base + sizeof g_buffer);
        printf("round trip %d %d\n", sly2_host_dma_pointer(sly2_host_dma_address(&g_buffer[10])) == &g_buffer[10],
               sly2_host_dma_address(&g_buffer[10]) == base + 80);
        printf("again %d, null %u %#llx, unknown %#llx\n", sly2_host_dma_register_region(g_buffer, sizeof g_buffer) == base,
               sly2_host_dma_address(nullptr), (unsigned long long)sly2_host_dma_pointer(0), (unsigned long long)sly2_host_dma_pointer(0x6FFF0000));
        uint8_t *spr = static_cast<uint8_t *>(sly2_host_scratchpad());
        printf("scratchpad %x %d\n", sly2_host_dma_address(spr + 0x100), sly2_host_dma_pointer(0x70000100) == spr + 0x100);
        printf("image: %x\n", sly2_host_dma_address(&g_far) != 0);
        sly2_host_dma_address(reinterpret_cast<void *>(0x1234));
    } else if (!strcmp(scenario, "console_address")) {
        uint32_t address = sly2_host_dma_address(reinterpret_cast<void *>(0x3F8E80));
        uint8_t *pointer = static_cast<uint8_t *>(sly2_host_dma_pointer(address));
        int zeros = 1;
        for (int index = 0; index < 64; index++) zeros &= pointer[index] == 0;
        printf("console %d %d %d\n", address != 0, sly2_host_dma_address(reinterpret_cast<void *>(0x3F8E90)) == address + 0x10, zeros);
    } else {
        sly2_host_gif_attach(Sink, nullptr);
        sly2_host_mmio_start();
        if (!strcmp(scenario, "cnt_end")) {
            g_buffer[0] = Tag(1, 1, 0); g_buffer[2] = 0x1111; g_buffer[3] = 0x2222;       // cnt, one quadword
            g_buffer[4] = Tag(1, 7, 0); g_buffer[6] = 0x3333;                              // end
            Start(base);
        } else if (!strcmp(scenario, "ref_and_next")) {
            g_other[0] = 0xAAAA; g_other[1] = 0xBBBB;
            g_buffer[0] = Tag(1, 3, other);                                                // ref: data at other, tag follows
            g_buffer[2] = Tag(0, 2, base + 0x80);                                          // next: jump
            g_buffer[16] = Tag(1, 4, other);                                               // refs
            g_buffer[18] = Tag(0, 7, 0);
            Start(base);
        } else if (!strcmp(scenario, "call_ret")) {
            g_buffer[0] = Tag(0, 5, base + 0x100);                                         // call
            g_buffer[2] = Tag(1, 7, 0); g_buffer[4] = 0x9999;                              // end, after the call returns
            g_buffer[32] = Tag(1, 1, 0); g_buffer[34] = 0x5555;                            // subroutine: cnt
            g_buffer[36] = Tag(0, 6, 0);                                                   // ret
            Start(base);
        } else if (!strcmp(scenario, "scratchpad")) {
            uint64_t *spr = static_cast<uint64_t *>(sly2_host_scratchpad());
            spr[0] = 0x7777; spr[1] = 0;
            g_buffer[0] = Tag(1, 3, 0x20, true);                                           // ref to scratchpad offset 0x20 flagged by bit 63
            reinterpret_cast<uint64_t *>(static_cast<uint8_t *>(sly2_host_scratchpad()) + 0x20)[0] = 0x8888;
            g_buffer[2] = Tag(0, 7, 0);
            Start(base);
        } else if (!strcmp(scenario, "normal_mode")) {
            g_buffer[0] = 0xCAFE; g_buffer[1] = 0xF00D;
            sly2_host_mmio_write32(0x1000A010, base);
            sly2_host_mmio_write32(0x1000A020, 1);
            sly2_host_mmio_write32(0x1000A000, 0x101);                                     // normal mode
            for (int attempt = 0; attempt < 2000 && (sly2_host_mmio_read32(0x1000A000) & 0x100); attempt++)
                std::this_thread::sleep_for(std::chrono::milliseconds(1));
        } else if (!strcmp(scenario, "detach")) {
            sly2_host_gif_attach(nullptr, nullptr);
            g_buffer[0] = Tag(0, 7, 0);
            Start(base);
        } else if (!strcmp(scenario, "bad_tag")) {
            Start(0x6FFF0000);
        } else if (!strcmp(scenario, "vif_direct")) {
            // VIF1: a quadword of codes (NOP, NOP, STCYCL, DIRECT of two quadwords), the two, then an UNPACK of 4 words
            // (V4-32, NUM 1: one quadword) whose data must be skipped, then a one-quadword DIRECT split over two runs
            uint32_t *words = reinterpret_cast<uint32_t *>(g_buffer);
            g_buffer[0] = Tag(3, 1, 0);                                                    // cnt: 3 quadwords
            words[4] = 0; words[5] = 0; words[6] = 0x01000101; words[7] = 0x50000002;      // codes
            g_buffer[4] = 0xA1; g_buffer[5] = 0xA2; g_buffer[6] = 0xA3; g_buffer[7] = 0xA4; // the DIRECT's data
            g_buffer[8] = Tag(3, 1, 0);                                                    // cnt: UNPACK + its quadword + DIRECT code
            words[20] = 0; words[21] = 0; words[22] = 0; words[23] = 0x6C010000;           // UNPACK V4-32 (0x6C), NUM 1; its data is the next quadword
            words[24] = 0xDEAD; words[25] = 0xDEAD; words[26] = 0xDEAD; words[27] = 0xDEAD; // skipped data
            words[28] = 0; words[29] = 0; words[30] = 0; words[31] = 0x50000001;           // DIRECT of one quadword
            g_buffer[16] = Tag(1, 7, 0);                                                   // end: the DIRECT's data
            g_buffer[18] = 0xB1; g_buffer[19] = 0xB2;
            StartVif1(base);
        } else if (!strcmp(scenario, "short_region")) {
            g_buffer[0] = Tag(1000, 1, 0);                                                 // more quadwords than the region holds
            Start(base);
        }
        sly2_host_mmio_stop();
        Print();
    }
    return 0;
}
"""

def quadword(low, high=0):
    """A quadword as the program prints it: its 16 bytes in memory order, little-endian doublewords."""
    return (low.to_bytes(8, "little") + high.to_bytes(8, "little")).hex()


EXPECTED = {
    "cnt_end": quadword(0x1111, 0x2222) + " " + quadword(0x3333, 0) + " (2 runs, 1 transfers)",
    "ref_and_next": quadword(0xAAAA, 0xBBBB) + " " + quadword(0xAAAA, 0xBBBB) + " (2 runs, 1 transfers)",
    "call_ret": quadword(0x5555, 0) + " " + quadword(0x9999, 0) + " (2 runs, 1 transfers)",
    "scratchpad": quadword(0x8888, 0) + " (1 runs, 1 transfers)",
    "normal_mode": quadword(0xCAFE, 0xF00D) + " (1 runs, 1 transfers)",
    "detach": "(0 runs, 0 transfers)",
    "bad_tag": "(0 runs, 1 transfers)",
    "vif_direct": quadword(0xA1, 0xA2) + quadword(0xA3, 0xA4) + " " + quadword(0xB1, 0xB2) + " (2 runs, 0 transfers)",
}


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class DmaAddressTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        (cls.build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-Wno-everything", "-I", str(HOST), "-I", str(HOST / "include"),
                   str(cls.build / "program.cpp"), str(HOST / "dma_address.cpp"), str(HOST / "vif1.cpp"), str(HOST / "vu1.cpp"), str(HOST / "mmio.cpp"), str(HOST / "kernel.cpp"),
                   str(HOST / "trap.cpp"), "-o", str(cls.build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        result = subprocess.run([str(self.build / "program"), name], capture_output=True, text=True, timeout=20)
        return result

    def chain(self, name):
        result = self.run_scenario(name)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_regions_get_ordered_aligned_synthetic_addresses_that_round_trip(self):
        result = self.run_scenario("translation")
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "first 10000, aligned 1, other beyond first 1")
        self.assertEqual(lines[1], "round trip 1 1")
        self.assertEqual(lines[2].split(",")[0], "again 1")
        self.assertIn("null 0 0,", lines[2])
        self.assertIn("unknown 0", lines[2])
        self.assertEqual(lines[3], "scratchpad 70000100 1")
        self.assertEqual(lines[4], "image: 1")

    def test_a_pointer_in_no_region_traps_and_names_it(self):
        result = self.run_scenario("translation")
        self.assertIn("trap: DMA address of the pointer 0x1234 is in no region the DMA can reach", result.stdout)
        self.assertNotEqual(result.returncode, 0)

    def test_a_console_address_in_main_memory_reads_zeros(self):
        """The movie player's display thread names its finish tag by an offset from a buffer it has not allocated: a pointer into the
        console's main memory range, which on the console is memory nobody wrote and here is a region of zeros."""
        self.assertEqual(self.chain("console_address"), "console 1 1 1")

    def test_cnt_and_end_deliver_the_data_after_each_tag(self):
        self.assertEqual(self.chain("cnt_end"), EXPECTED["cnt_end"])

    def test_ref_and_refs_deliver_the_data_at_the_address_and_next_jumps(self):
        self.assertEqual(self.chain("ref_and_next"), EXPECTED["ref_and_next"])

    def test_call_and_ret_return_to_the_tag_after_the_called_data(self):
        self.assertEqual(self.chain("call_ret"), EXPECTED["call_ret"])

    def test_a_tag_can_name_the_scratchpad_with_bit_63(self):
        self.assertEqual(self.chain("scratchpad"), EXPECTED["scratchpad"])

    def test_normal_mode_delivers_the_run_at_madr(self):
        self.assertEqual(self.chain("normal_mode"), EXPECTED["normal_mode"])

    def test_vif1_passes_only_the_direct_data_to_the_sink_and_skips_an_unpack(self):
        self.assertEqual(self.chain("vif_direct"), EXPECTED["vif_direct"])  # the UNPACK data (0xDEAD words) never reaches the sink

    def test_a_tag_longer_than_its_region_is_clamped_and_reported(self):
        result = self.run_scenario("short_region")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("only", result.stderr)

    def test_a_detached_sink_gets_nothing_and_an_unreachable_tag_ends_the_chain(self):
        self.assertEqual(self.chain("detach"), EXPECTED["detach"])
        self.assertEqual(self.chain("bad_tag"), EXPECTED["bad_tag"])


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host VIF1 and VU1 (port/sly2/host/vif1.cpp, vu1.cpp), with VIF codes and microprograms written here."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <cstdio>
#include <cstring>
#include <vector>
#include "vif1.h"
using namespace sly2::host;

static void Sink(void *, const void *data, uint32_t quadwords) {
    const uint32_t *words = static_cast<const uint32_t *>(data);
    printf("gif");
    for (uint32_t index = 0; index < quadwords * 4; index++) printf(" %x", words[index]);
    printf("\n");
}

static uint32_t Code(uint32_t command, uint32_t count, uint32_t immediate) { return command << 24 | count << 16 | immediate; }
static void Feed(Vif1 &vif, const std::vector<uint32_t> &words) { vif.feed(words.data(), words.size()); }
static void Show(Vif1 &vif, uint32_t address, uint32_t count) {
    for (uint32_t index = address; index < address + count; index++) {
        const uint32_t *words = vif.vu().data[index];
        printf("%u: %x %x %x %x\n", index, words[0], words[1], words[2], words[3]);
    }
}

// the lower and upper halves of the instructions used here
enum : uint32_t { UPPER_NOP = 0x2FF, END = 0x40000000, LOWER_NOP = 0x8000033C, IMMEDIATE = 0x80000000 };
static uint32_t Lq(int target, int offset, int base) { return 0xFu << 21 | target << 16 | base << 11 | (offset & 0x7FF); }
static uint32_t Sq(int source, int offset, int base) { return 1u << 25 | 0xFu << 21 | base << 16 | source << 11 | (offset & 0x7FF); }
static uint32_t Iaddiu(int target, int source, int value) { return 8u << 25 | target << 16 | source << 11 | value; }
static uint32_t Xtop(int target) { return 0x40u << 25 | target << 16 | 0x6BC; }
static uint32_t Xgkick(int source) { return 0x40u << 25 | source << 11 | 0x6FC; }
static uint32_t Ibne(int target, int source, int instructions) { return 0x29u << 25 | target << 16 | source << 11 | (instructions & 0x7FF); }
static uint32_t Branch(int instructions) { return 0x20u << 25 | (instructions & 0x7FF); }
static uint32_t Add(int target, int left, int right) { return 0xFu << 21 | right << 16 | left << 11 | target << 6 | 0x28; }

static void Upload(Vif1 &vif, const std::vector<uint32_t> &program, uint32_t address = 0) {
    Feed(vif, {Code(0x4A, program.size() / 2, address)});
    Feed(vif, program);
}

int main(int, char **argv) {
    const char *scenario = argv[1];
    static Vif1 vif(Sink, nullptr);
    if (!strcmp(scenario, "interrupt")) {  // the memory a handler sees is that of its own code, not of what follows
        static Vif1 *seen = &vif;
        vif.set_interrupt([] { printf("%x\n", seen->vu().data[0][0]); });
        Feed(vif, {Code(0x60, 1, 0), 1, Code(0x90, 0, 0), Code(0x60, 1, 0), 2, Code(0xE0, 1, 0), 3, Code(0x60, 1, 0), 4});
    } else if (!strcmp(scenario, "formats")) {
        Feed(vif, {Code(0x01, 0, 0x0101)});
        Feed(vif, {Code(0x6C, 1, 0), 1, 2, 3, 4});              // V4-32
        Feed(vif, {Code(0x60, 1, 1), 7});                       // S-32: every lane
        Feed(vif, {Code(0x65, 2, 2), 0x0002FFFF, 0x00040003});  // V2-16, sign extended
        Feed(vif, {Code(0x65, 1, 4 | 0x4000), 0x0002FFFF});     // the same unsigned
        Feed(vif, {Code(0x6F, 1, 5), 0x0000FFFF});              // V4-5: a 5551 colour
        Show(vif, 0, 2);
        printf("%x %x, %x %x\n", vif.vu().data[2][0], vif.vu().data[2][1], vif.vu().data[3][0], vif.vu().data[3][1]);
        printf("%x %x\n", vif.vu().data[4][0], vif.vu().data[4][1]);
        Show(vif, 5, 1);
    } else if (!strcmp(scenario, "skipping")) {
        Feed(vif, {Code(0x01, 0, 0x0102), Code(0x6C, 2, 8), 1, 1, 1, 1, 2, 2, 2, 2});  // one written of every two
        Show(vif, 8, 3);
    } else if (!strcmp(scenario, "mask")) {
        // the first vector's lanes: data, row, column, protected
        Feed(vif, {Code(0x01, 0, 0x0101), Code(0x30, 0, 0), 10, 11, 12, 13, Code(0x31, 0, 0), 20, 21, 22, 23});
        Feed(vif, {Code(0x20, 0, 0), 0xE4, Code(0x7C, 1, 0), 1, 2, 3, 4});
        Show(vif, 0, 1);
    } else if (!strcmp(scenario, "offset mode")) {
        Feed(vif, {Code(0x01, 0, 0x0101), Code(0x30, 0, 0), 10, 11, 12, 13, Code(0x05, 0, 1), Code(0x6C, 1, 0), 1, 2, 3, 4});
        Show(vif, 0, 1);
    } else if (!strcmp(scenario, "split")) {
        const uint32_t words[] = {Code(0x01, 0, 0x0101), Code(0x6C, 1, 3), 1, 2, 3, 4, Code(0x50, 0, 1), 5, 6, 7, 8};
        for (const uint32_t &word : words) vif.feed(&word, 1);
        Show(vif, 3, 1);
    } else if (!strcmp(scenario, "double buffer")) {
        Upload(vif, {Xtop(1), UPPER_NOP, Iaddiu(2, 0, 5), UPPER_NOP, Sq(0, 0, 1), UPPER_NOP | END, LOWER_NOP, UPPER_NOP});
        Feed(vif, {Code(0x01, 0, 0x0101), Code(0x03, 0, 16), Code(0x02, 0, 32)});
        for (int time = 0; time < 3; time++) {
            Feed(vif, {Code(0x6C, 1, 0x8001), 1u + time, 0, 0, 0, Code(0x14, 0, 0)});
            printf("top %u\n", vif.vu().top);
        }
        printf("%u %u, programs %d\n", vif.vu().data[17][0], vif.vu().data[49][0], (int)vif.programs());
    } else if (!strcmp(scenario, "kick")) {
        // doubles a vector, stores it behind a tag and kicks the packet
        Upload(vif, {Lq(1, 0, 0), UPPER_NOP, LOWER_NOP, Add(2, 1, 1), Sq(2, 2, 0), UPPER_NOP, Iaddiu(3, 0, 1), UPPER_NOP,
                     Xgkick(3), UPPER_NOP | END, LOWER_NOP, UPPER_NOP}, 4);
        Feed(vif, {Code(0x01, 0, 0x0101), Code(0x6C, 2, 0), 0x3F800000, 0x40000000, 0, 0xBF800000, 0x8001, 0x10000000, 0xE, 0, Code(0x14, 0, 4)});
        printf("kicks %d\n", (int)vif.kicks());
    } else if (!strcmp(scenario, "no end")) {
        Upload(vif, {Xgkick(0), UPPER_NOP | END, LOWER_NOP, UPPER_NOP});
        Feed(vif, {Code(0x01, 0, 0x0101), Code(0x6C, 1, 0), 0x0400, 0x10000000, 0xE, 0, Code(0x14, 0, 0), Code(0x50, 0, 1), 1, 2, 3, 4});
    } else if (!strcmp(scenario, "loop")) {
        // counts to 5: the slot behind the branch runs each time
        Upload(vif, {Iaddiu(1, 0, 5), UPPER_NOP, Iaddiu(2, 2, 1), UPPER_NOP, LOWER_NOP, UPPER_NOP, Ibne(2, 1, -3), UPPER_NOP,
                     Iaddiu(3, 3, 1), UPPER_NOP, LOWER_NOP, UPPER_NOP | END, LOWER_NOP, UPPER_NOP});
        Feed(vif, {Code(0x14, 0, 0)});
        printf("%d %d\n", vif.vu().vi[2], vif.vu().vi[3]);
    } else if (!strcmp(scenario, "stalls")) {
        // Q shows seven cycles after the division: how many instructions it takes to see it tells how long the ones between waited
        constexpr uint32_t kDivide = 0x80000000 | 3u << 23 | 3u << 21 | 0x3BC, kAddQ = 1u << 21 | 2 << 6 | 0x20;  // Q = w / w, vf2.w = w + Q
        const uint32_t load = 4u << 25 | 8u << 21 | (1u | 16) << 16;  // vi1; the number's fifth bit means nothing
        const uint32_t load_vector = Lq(1, 0, 0), add = Add(3, 1, 1);
        for (uint32_t kind = 0; kind < 4; kind++) {
            for (uint32_t between = 0; between < 7; between++) {
                std::vector<uint32_t> program = {kDivide, UPPER_NOP};
                if (kind == 1) program.insert(program.end(), {load, UPPER_NOP, Iaddiu(2, 1, 0), UPPER_NOP});
                if (kind == 2) program.insert(program.end(), {load_vector, UPPER_NOP, LOWER_NOP, add});
                if (kind == 3) program.insert(program.end(), {load_vector, UPPER_NOP, Branch(1), UPPER_NOP, LOWER_NOP, UPPER_NOP, LOWER_NOP, add});
                for (uint32_t index = 0; index < between; index++) program.insert(program.end(), {LOWER_NOP, UPPER_NOP});
                program.insert(program.end(), {LOWER_NOP, kAddQ, LOWER_NOP, UPPER_NOP | END, LOWER_NOP, UPPER_NOP});
                Upload(vif, program);
                vif.vu().q = 0;
                Feed(vif, {Code(0x14, 0, 0)});
                printf("%g", vif.vu().vf[2].f[3]);
            }
            printf("\n");
        }
    } else if (!strcmp(scenario, "endless")) {
        Upload(vif, {Branch(-1), UPPER_NOP, LOWER_NOP, UPPER_NOP});
        Feed(vif, {Code(0x14, 0, 0)});
        printf("failed %d\n", (int)vif.failed_programs());
    }
    return 0;
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class Vif1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        source = Path(cls.directory.name) / "vif1_test.cpp"
        source.write_text(PROGRAM)
        cls.program = Path(cls.directory.name) / "vif1_test"
        subprocess.run(["clang++", "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(HOST), str(source), str(HOST / "vif1.cpp"),
                        str(HOST / "vu1.cpp"), "-o", str(cls.program)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def output(self, scenario):
        finished = subprocess.run([str(self.program), scenario], capture_output=True, text=True, timeout=60)
        self.assertEqual(finished.returncode, 0, finished.stderr)
        return finished.stdout.splitlines()

    def test_unpack_formats(self):
        self.assertEqual(self.output("formats"), ["0: 1 2 3 4", "1: 7 7 7 7", "ffffffff 2, 3 4", "ffff 2", "5: f8 f8 f8 80"])

    def test_a_skipping_cycle_leaves_gaps(self):
        self.assertEqual(self.output("skipping"), ["8: 1 1 1 1", "9: 0 0 0 0", "10: 2 2 2 2"])

    def test_the_mask_picks_data_row_column_or_nothing(self):
        self.assertEqual(self.output("mask"), ["0: 1 b 14 0"])

    def test_the_offset_mode_adds_the_row(self):
        self.assertEqual(self.output("offset mode"), ["0: b d f 11"])

    def test_a_code_and_its_data_may_come_in_pieces(self):
        self.assertEqual(self.output("split"), ["gif 5 6 7 8", "3: 1 2 3 4"])

    def test_programs_alternate_between_the_two_buffers(self):
        self.assertEqual(self.output("double buffer"), ["top 16", "top 48", "top 16", "3 2, programs 3"])

    def test_a_program_computes_and_kicks_its_packet(self):
        self.assertEqual(self.output("kick"), ["gif 8001 10000000 e 0 40000000 40800000 0 c0000000", "kicks 1"])

    def test_a_packet_without_end_does_not_reach_the_gif(self):
        self.assertEqual(self.output("no end"), ["gif 1 2 3 4"])

    def test_a_branch_runs_the_instruction_behind_it(self):
        self.assertEqual(self.output("loop"), ["5 5"])

    def test_the_interrupt_bit_calls_the_handler_when_its_code_is_done(self):
        self.assertEqual(self.output("interrupt"), ["1", "3"])

    def test_an_instruction_waits_for_the_registers_it_reads(self):
        # nothing between, a loaded integer read, a loaded vector read, and that read behind a branch
        self.assertEqual(self.output("stalls"), ["1111112", "1222222", "1222222", "1222222"])

    def test_a_program_that_never_ends_is_stopped(self):
        self.assertEqual(self.output("endless"), ["failed 1"])


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the translated VU1 programs (port/tools/vu1_programs.py, vu1_translate.cpp), with a program written here: they do what the interpreter does."""

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
sys.path.insert(0, str(ROOT / "port" / "tools"))
import vu1_programs  # noqa: E402

NOP, UPPER_NOP, END = 0x8000033C, 0x2FF, 0x40000000


def lower(operation, target=0, source=0, immediate=0, mask=0):
    return operation << 25 | mask << 21 | target << 16 | source << 11 | (immediate & 0x7FF)


def program():
    """Doubles the vectors of a count in a subroutine that also divides, keeps the address to go on at in the memory and ends; started at 1 it jumps
    there and stores Q and the flags."""
    add = 0xF << 21 | 1 << 16 | 1 << 11 | 2 << 6 | 0x28              # vf2 = vf1 + vf1
    add_q = 0xF << 21 | 2 << 11 | 3 << 6 | 0x20                      # vf3 = vf2 + Q
    divide = 0x80000000 | 3 << 21 | 1 << 16 | 0x3BC                  # Q = vf0.w / vf1.x
    code = [
        (lower(0x20, immediate=3), UPPER_NOP),                       # 0: to 4
        (lower(0x04, 5, 0, 40, 8), UPPER_NOP),                       # 1: the address kept (also behind the branch)
        (lower(0x24, 0, 5), UPPER_NOP),                              # 2: jump there
        (NOP, UPPER_NOP),
        (lower(0x04, 1, 0, 0, 8), UPPER_NOP),                        # 4: the count, from quadword 0
        (lower(0x08, 2, 0, 1), UPPER_NOP),                           # 5: vi2 = 1
        (lower(0x21, 15, 0, 9), UPPER_NOP),                          # 6: call 16
        (lower(0x00, 1, 2, 0, 15), UPPER_NOP),                       # 7: vf1 from vi2, in the slot behind the call
        (lower(0x09, 1, 1, 1), UPPER_NOP),                           # 8: one less
        (NOP, UPPER_NOP),
        (lower(0x29, 1, 0, -5), UPPER_NOP),                          # 10: again from 6
        (lower(0x08, 2, 2, 1), UPPER_NOP),
        (lower(0x08, 6, 0, 22), UPPER_NOP),                          # 12: the address to go on at
        (lower(0x05, 6, 0, 40, 8), UPPER_NOP),
        (NOP, UPPER_NOP | END),                                      # 14
        (NOP, UPPER_NOP),
        (divide, UPPER_NOP),                                         # 16: the subroutine
        (NOP, add),
        (NOP, add_q),                                                # reads vf2 (waits for it) and the Q there is by then
        (lower(0x01, 2, 3, 20, 15), UPPER_NOP),                      # 19: vf3 to vi2 + 20
        (lower(0x24, 0, 15), UPPER_NOP),
        (NOP, UPPER_NOP),
        (0x800003BF, UPPER_NOP),                                     # 22: WAITQ
        (NOP, add_q),
        (lower(0x1A, 7, 1, 0), UPPER_NOP),                           # the flags of what came before
        (lower(0x01, 0, 3, 41, 15), UPPER_NOP),
        (lower(0x05, 7, 0, 42, 15), UPPER_NOP | END),
        (NOP, UPPER_NOP),
    ]
    code += [(NOP, UPPER_NOP)] * (258 - len(code))                   # longer than one upload
    return b"".join(struct.pack("<II", *words) for words in code)


def mark_program():
    """Moves the integer 0xFFFF9000 through the float unit, times one and plus zero: MULAw, MADDx and then MULw, ADDx."""
    every, one_w, zero_x = 0xF << 21, 0 << 16, 0 << 16
    code = [
        (lower(0x09, 1, 0, 0) | 0xE << 21, UPPER_NOP),               # vi1 = -0x7000
        (NOP, UPPER_NOP),
        (0x80000000 | every | 1 << 16 | 1 << 11 | 0x3FD, UPPER_NOP),  # vf1 = vi1, its sign extended
        (NOP, every | one_w | 1 << 11 | 0x1BF),                      # ACC = vf1 * vf0.w
        (NOP, every | zero_x | 1 << 11 | 2 << 6 | 0x08),             # vf2 = ACC + vf1 * vf0.x
        (NOP, every | one_w | 1 << 11 | 3 << 6 | 0x1B),              # vf3 = vf1 * vf0.w
        (NOP, every | zero_x | 3 << 11 | 3 << 6 | 0x00),             # vf3 = vf3 + vf0.x
        (lower(0x01, 0, 2, 20, 15), UPPER_NOP),
        (lower(0x01, 0, 3, 21, 15), UPPER_NOP | END),
        (NOP, UPPER_NOP),
    ]
    return b"".join(struct.pack("<II", *words) for words in code)


DRIVER = r"""
#include <cstdio>
#include <cstring>
#include "vu1_native.h"
using namespace sly2::host;
int main(int argument_count, char **arguments) {
    if (!strcmp(arguments[2], "native")) use_translated_vu1_programs();
    Vu1 vu;
    FILE *file = fopen(arguments[1], "rb");
    if (argument_count < 3 || file == nullptr) return 1;
    size_t size = fread(vu.program, 1, sizeof vu.program, file);
    fclose(file);
    for (int index = 1; index < 12; index++) for (int lane = 0; lane < 4; lane++) { float value = index * 1.5f - lane; memcpy(&vu.data[index][lane], &value, 4); }
    vu.data[0][0] = 7;
    for (uint32_t start : {0u, 8u, 0u, 8u, 32u}) {  // 32 is not among the starts the translator is given
        printf("%d", vu.run(start));
        printf(" %x %x %x %x %x", vu.mac, vu.status, vu.clip, vu.pc, vu.vi[7]);
        for (const auto &quadword : vu.data) for (uint32_t word : quadword) if (word != 0) printf(" %x", word);
        printf("\n");
    }
    fprintf(stderr, "%d", size != 0 && vu.native != nullptr);
}
"""


class FindProgramsTest(unittest.TestCase):
    def test_a_program_is_put_together_from_its_uploads(self):
        whole = program()
        image = b"\1" * 12 + struct.pack("<I", 0x4A000000) + whole[:2048] + bytes(4) + struct.pack("<I", 0x4A020100) + whole[2048:] + bytes(64)
        self.assertEqual(vu1_programs.find_programs(image), [whole])


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class TranslatedProgramTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.build = Path(cls.directory.name)
        vu1_programs.translate([program()], [(0, 1)], cls.build / "vu1_translated.cpp")
        (cls.build / "driver.cpp").write_text(DRIVER)
        subprocess.run(["clang++", "-std=c++20", "-O1", "-w", "-ffp-contract=off", "-I", str(HOST), str(cls.build / "driver.cpp"), str(cls.build / "vu1_translated.cpp"),
                        str(HOST / "vu1.cpp"), "-o", str(cls.build / "driver")], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_driver(self, how):
        done = subprocess.run([str(self.build / "driver"), str(self.build / "vu1_program_0.bin"), how], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def test_it_leaves_what_the_interpreter_leaves(self):
        interpreted = self.run_driver("interpreted")
        self.assertTrue(interpreted.stdout.startswith("1 "))
        self.assertEqual(self.run_driver("native").stdout, interpreted.stdout)

    def test_an_integer_that_looks_like_a_huge_number_passes_the_float_unit(self):
        path = self.build / "mark.bin"
        path.write_bytes(mark_program())
        done = subprocess.run([str(self.build / "driver"), str(path), "interpreted"], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.splitlines()[0].split().count("ffff9000"), 8)

    def test_the_program_in_the_memory_is_recognized(self):
        self.assertEqual((self.run_driver("interpreted").stderr, self.run_driver("native").stderr), ("0", "1"))

    def test_the_jump_to_the_kept_address_is_foreseen(self):
        translated = (self.build / "vu1_translated.cpp").read_text()
        self.assertIn("switch (taken) { case 176: goto", translated)


if __name__ == "__main__":
    unittest.main()

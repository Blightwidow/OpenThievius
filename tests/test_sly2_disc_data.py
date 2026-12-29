# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the globals filled from the player's disc (port/tools/disc_data.py, port/sly2/host/disc_data.cpp), on an image made here."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
sys.path.insert(0, str(ROOT / "port" / "tools"))

import disc_data  # noqa: E402

ADDRESSES = {"g_speed": 0x100000, "g_name": 0x100008, "g_table": 0x100010, "g_object": 0x100020, "g_count": 0x100030, "g_cleared": 0x100040,
             "RO_00259DF0": 0x259DF0, "RO_0025A000": 0x25A000, "RO_00262320": 0x262320}
DECLARATIONS = """
extern "C" const float g_speed; // extern void *g_speed;
extern char g_name[];
extern int g_table[4];
extern struct SO *g_object;
extern int g_count;
extern float g_cleared;
"""
STAND_INS = "".join("unsigned char %s[0x%X] __attribute__((aligned(16)));\n" % (name, 0x40) for name in ADDRESSES)

PROGRAM = r"""
#include <cstdio>
#include <cstring>
#include "disc_data.h"
extern "C" {
extern unsigned char g_speed[], g_name[], g_table[], g_object[], g_count[], g_cleared[], RO_00259DF0[], RO_0025A000[], RO_00262320[];
int sly2_host_cd_find_file(const char *, uint32_t *, uint32_t *) { return 0; }
int sly2_host_cd_read_sectors(uint32_t, uint32_t, void *) { return 0; }
}
static uint8_t g_image[0x200];
static void Word(uint32_t offset, uint32_t value) { memcpy(g_image + offset, &value, 4); }
int main() {
    memcpy(g_image, "\x7F" "ELF\1\1", 6);
    Word(28, 52);           // the program headers
    g_image[44] = 1;
    Word(52, 1); Word(56, 0x100); Word(60, 0x100000); Word(68, 0x40); Word(72, 0x100);
    const float speed = 2.5f;
    memcpy(g_image + 0x100, &speed, 4);
    memcpy(g_image + 0x108, "sly", 4);
    Word(0x110, 0x100020);  // an address: the table is not copied
    Word(0x120, 0x100020);
    Word(0x130, 12);
    memset(g_cleared, 1, 4);
    printf("copied %d\n", sly2_host_copy_disc_data(sly2_host_disc_data, g_image, sizeof g_image));
    float read_speed; int count, table, object;
    memcpy(&read_speed, g_speed, 4); memcpy(&count, g_count, 4); memcpy(&table, g_table, 4); memcpy(&object, g_object, 4);
    printf("%g %s %d table %d object %d cleared %d\n", read_speed, (char *)g_name, count, table, object, g_cleared[0]);
    printf("programs %lx %lx\n", (long)(RO_0025A000 - RO_00259DF0), (long)(RO_00262320 - RO_00259DF0));
    printf("not an executable %d\n", sly2_host_copy_disc_data(sly2_host_disc_data, g_image + 1, 0x100));
}
"""


class DiscDataTests(unittest.TestCase):
    def test_types_are_read_from_declarations_and_not_from_comments(self):
        types = disc_data.declared_types([DECLARATIONS], {"g_speed", "g_object"})
        self.assertEqual(types, {"g_speed": {"float"}, "g_object": {"SO*"}})

    def test_a_pointer_is_not_in_the_table(self):
        with tempfile.TemporaryDirectory() as directory:
            stubs = Path(directory) / "stubs.c"
            stubs.write_text(STAND_INS)
            names = disc_data.write_table(stubs, [DECLARATIONS], ADDRESSES.get, ADDRESSES.values())
        self.assertEqual(names, [disc_data.MICROCODE_BLOCK, "g_speed", "g_name", "g_table", "g_count", "g_cleared"])

    @unittest.skipUnless(shutil.which("clang++"), "needs clang++")
    def test_the_program_copies_the_plain_data(self):
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            (build / "stubs.c").write_text(STAND_INS)
            disc_data.write_table(build / "stubs.c", [DECLARATIONS], ADDRESSES.get, ADDRESSES.values())
            (build / "main.cpp").write_text(PROGRAM)
            subprocess.run(["clang", "-w", "-fno-common", "-I", str(HOST), "-c", str(build / "stubs.c"), "-o", str(build / "stubs.o")], check=True)
            subprocess.run(["clang++", "-std=c++20", "-w", "-I", str(HOST), str(build / "main.cpp"), str(HOST / "disc_data.cpp"), str(build / "stubs.o"),
                            "-o", str(build / "program")], check=True)
            finished = subprocess.run([str(build / "program")], capture_output=True, text=True, timeout=60)
        self.assertEqual(finished.stdout.splitlines(), ["copied 3", "2.5 sly 12 table 0 object 0 cleared 1", "programs 210 8530", "not an executable -1"])


if __name__ == "__main__":
    unittest.main()

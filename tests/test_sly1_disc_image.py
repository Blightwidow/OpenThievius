# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for Sly 1's disc image service (port/runtime/disc_image.cpp), which reads through the disc reader both games share.

The Sly 1 build itself needs a Linux i386 toolchain; this builds disc_image.cpp and disc_reader.cpp alone with a stand-in for the guest's
memory and checks what the split could have broken: the reads into guest RAM from cooked and raw images, the sector count, and the
extracted-resource catalog that is tried before the image."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_sly2_host_cd as cd

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / "port" / "runtime"

PROGRAM = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "openrac/disc_image.h"
#include "openrac/guest.h"
#include "openrac/host_env.h"

static uint8_t g_ram[0x40000];
extern "C" {
uint8_t *openrac_guest_base = g_ram;
uint32_t openrac_guest_ram_size = sizeof g_ram;
void openrac_guest_missing(const char *name) { fprintf(stderr, "missing: %s\n", name); }
const char *openrac_env_string(const char *) { return nullptr; }
gaddr openrac_guest_last_called_address_for_thread(uint32_t) { return 0; }
uint32_t openrac_guest_current_thread_id(void) { return 0; }
void openrac_guest_sif_set_register(uint32_t, uint32_t) {}
}

int main(int, char **argv) {
    if (!openrac_guest_disc_open(argv[1])) { printf("open failed\n"); return 1; }
    printf("sectors %u\n", openrac_guest_disc_sector_count());
    memset(g_ram, 0xEE, sizeof g_ram);
    int ok = openrac_guest_disc_read(atoi(argv[2]), atoi(argv[3]), 0x1000);
    printf("read %d\n", ok);
    unsigned long sum = 0;
    for (int index = 0; index < atoi(argv[3]) * 2048; index++) sum = sum * 31 + g_ram[0x1000 + index];
    printf("sum %lu\n", sum);
    printf("after %02x\n", g_ram[0x1000 + atoi(argv[3]) * 2048]);
    int outside = openrac_guest_disc_read(0, 1, 0xFFFFFFF0u);
    printf("outside %d\n", outside);
    return 0;
}
"""


def checksum(data):
    total = 0
    for byte in data:
        total = (total * 31 + byte) % (1 << 64)
    return total


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class Sly1DiscImageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.build = Path(cls.directory.name)
        (cls.build / "program.cpp").write_text(PROGRAM)
        done = subprocess.run(["clang++", "-std=c++20", "-w", "-I", str(RUNTIME / "include"), str(cls.build / "program.cpp"),
                               str(RUNTIME / "disc_image.cpp"), str(RUNTIME / "disc_reader.cpp"), "-o", str(cls.build / "program")],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_program(self, image, first, count, environment=None):
        path = self.build / "disc.bin"
        path.write_bytes(image)
        done = subprocess.run([str(self.build / "program"), str(path), str(first), str(count)], capture_output=True, text=True,
                              env=dict(os.environ, **(environment or {})))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return dict(line.split(" ", 1) for line in done.stdout.splitlines())

    def expected(self, first, count):
        return checksum(b"".join(cd.sector_data(index) for index in range(first, first + count)))

    def test_a_cooked_image_is_read_into_guest_memory(self):
        result = self.run_program(cd.cooked_image(), 3, 5)
        self.assertEqual((result["sectors"], result["read"], int(result["sum"])), (str(cd.SECTORS), "1", self.expected(3, 5)))

    def test_a_raw_mode_1_image_gives_the_same_sectors(self):
        result = self.run_program(cd.raw_image(1), 3, 5)
        self.assertEqual((result["sectors"], int(result["sum"])), (str(cd.SECTORS), self.expected(3, 5)))

    def test_a_raw_mode_2_image_gives_the_same_sectors(self):
        result = self.run_program(cd.raw_image(2), 3, 5)
        self.assertEqual((result["sectors"], int(result["sum"])), (str(cd.SECTORS), self.expected(3, 5)))

    def test_a_read_writes_exactly_the_sectors_asked_for(self):
        self.assertEqual(self.run_program(cd.cooked_image(), 3, 5)["after"], "ee")

    def test_a_destination_outside_guest_memory_is_refused(self):
        self.assertEqual(self.run_program(cd.cooked_image(), 3, 1)["outside"], "0")

    def test_an_extracted_resource_is_read_in_place_of_the_image(self):
        with tempfile.TemporaryDirectory() as catalog:
            resource = bytes((index * 5 + 1) & 0xFF for index in range(2 * 2048))
            (Path(catalog) / "res.bin").write_bytes(resource)
            (Path(catalog) / "catalog.tsv").write_text("h\th\th\th\th\th\th\th\n" + "a\tb\t10\td\t2\tf\tg\tres.bin\n")
            result = self.run_program(cd.cooked_image(), 10, 2, {"OPENRAC_SLY1_CATALOG_DIR": catalog})
        self.assertEqual(int(result["sum"]), checksum(resource))


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host CD services (port/sly2/host/cd_services.cpp)."""

import shutil
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
RUNTIME = ROOT / "port" / "runtime"

SECTORS = 40
VOLUME_DESCRIPTOR = b"\x01CD001\x01"
SYNC = b"\x00" + b"\xff" * 10 + b"\x00"


def sector_data(index):
    """2048 bytes: the volume descriptor at sector 16, otherwise a pattern of the index."""
    if index == 16:
        return VOLUME_DESCRIPTOR + bytes(2048 - len(VOLUME_DESCRIPTOR))
    return bytes((index * 7 + position) & 0xFF for position in range(2048))


def cooked_image():
    return b"".join(sector_data(index) for index in range(SECTORS))


def raw_image(mode):
    sectors = []
    for index in range(SECTORS):
        header = SYNC + bytes([0, 2, index, mode])
        subheader = bytes(8) if mode == 2 else b""
        padding = bytes(2352 - len(header) - len(subheader) - 2048)
        sectors.append(header + subheader + sector_data(index) + padding)
    return b"".join(sectors)


PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "cd_services.h"

static uint32_t Crc(const unsigned char *data, int size) {
    // the loop UpdateCd runs over the sector it reads: no final inversion
    uint32_t table[256];
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
        table[i] = c;
    }
    uint32_t crc = 0xFFFFFFFFu;
    for (int i = 0; i < size; i++) crc = table[(crc ^ data[i]) & 0xFF] ^ (crc >> 8);
    return crc;
}

static int Matches(const unsigned char *buffer, int index) {
    for (int p = 0; p < 2048; p++) {
        unsigned char expected = (index == 16) ? (p < 7 ? (unsigned char)"\x01" "CD001\x01"[p] : 0) : (unsigned char)((index * 7 + p) & 0xFF);
        if (buffer[p] != expected) return 0;
    }
    return 1;
}

int main(int argc, char **argv) {
    const char *scenario = argc > 1 ? argv[1] : "";
    const char *image = argc > 2 ? argv[2] : "";
    static unsigned char buffer[2048 * 4];
    if (!strcmp(scenario, "read")) {
        printf("open %d, %u sectors\n", sly2_host_cd_open(image), sly2_host_cd_sector_count());
        memset(buffer, 0, sizeof buffer);
        printf("read one %d, matches %d\n", sceCdRead(5, 1, buffer, 0), Matches(buffer, 5));
        memset(buffer, 0, sizeof buffer);
        printf("read three %d, matches %d %d %d\n", sceCdRead(10, 3, buffer, 0), Matches(buffer, 10),
               Matches(buffer + 2048, 11), Matches(buffer + 4096, 12));
        printf("volume descriptor %d, matches %d\n", sceCdRead(16, 1, buffer, 0), Matches(buffer, 16));
        printf("error %d\n", sceCdGetError());
        printf("last sector %d matches %d\n", sceCdRead(39, 1, buffer, 0), Matches(buffer, 39));
        printf("zero sectors %d\n", sceCdRead(3, 0, buffer, 0));
    } else if (!strcmp(scenario, "past_the_end")) {
        sly2_host_cd_open(image);
        printf("two from the last %d error %x\n", sceCdRead(39, 2, buffer, 0), sceCdGetError());
        printf("beyond %d error %x\n", sceCdRead(40, 1, buffer, 0), sceCdGetError());
        printf("wrapping %d\n", sceCdRead(0xFFFFFFFFu, 2, buffer, 0));
        printf("null buffer %d\n", sceCdRead(1, 1, nullptr, 0));
        printf("a good read clears the error %d error %x\n", sceCdRead(1, 1, buffer, 0), sceCdGetError());
    } else if (!strcmp(scenario, "no_disc")) {
        printf("read %d error %x\n", sceCdRead(1, 1, buffer, 0), sceCdGetError());
        printf("disk type %d ready %d sectors %u\n", sceCdGetDiskType(), sceCdDiskReady(0), sly2_host_cd_sector_count());
        sly2_host_cd_open(image);
        printf("disk type %x ready %d\n", sceCdGetDiskType(), sceCdDiskReady(0));
        sly2_host_cd_close();
        printf("closed again: type %d read %d\n", sceCdGetDiskType(), sceCdRead(1, 1, buffer, 0));
    } else if (!strcmp(scenario, "bad_images")) {
        printf("open a good one %d\n", sly2_host_cd_open(image));
        printf("missing %d null %d\n", sly2_host_cd_open("/nonexistent/disc.iso"), sly2_host_cd_open(nullptr));
        printf("the disc stays open: read %d\n", sceCdRead(5, 1, buffer, 0));
    } else if (!strcmp(scenario, "rejects")) {
        printf("open %d\n", sly2_host_cd_open(image));
    } else if (!strcmp(scenario, "calls")) {
        sly2_host_cd_open(image);
        printf("sync %d %d\n", sceCdSync(0), sceCdSync(1));
        printf("break %d mmode %d read position %d\n", sceCdBreak(), sceCdMmode(2), sceCdGetReadPos());
        printf("alias read %d matches %d\n", sceCdRead_14BC78(7, 1, buffer, 0), Matches(buffer, 7));
        printf("alias sync %d %d\n", sceCdSync_14BD30(1), sceCdSync_1327E0(1));
    } else if (!strcmp(scenario, "game_read_loop")) {
        sly2_host_cd_open(image);
        // ReadCdDirect: ask until a read is accepted, syncing and fetching the error between tries; UpdateCd then reads one
        // sector, waits with the non-blocking sync until it is done, and checks a sum over its 0x800 bytes
        int result, tries = 0;
        do {
            result = sceCdRead_14BC78(21, 1, buffer, 0);
            if (result == 1) break;
            sceCdSync(0);
            (void)sceCdGetError();
            tries++;
        } while (tries < 5);
        int done = sceCdSync_14BD30(1) == 0;
        printf("accepted %d after %d tries, completed %d\n", result == 1, tries, done);
        printf("sum %08x\n", Crc(buffer, 2048));
    }
    return 0;
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class HostCdTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-Wno-everything", "-I", str(HOST), "-I", str(RUNTIME / "include"), str(build / "program.cpp"),
                   str(HOST / "cd_services.cpp"), str(RUNTIME / "disc_reader.cpp"), "-o", str(build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr)
        cls.program = build / "program"
        cls.images = {
            "cooked": build / "cooked.iso",
            "raw1": build / "raw1.bin",
            "raw2": build / "raw2.bin",
            "short": build / "short.iso",
            "no_volume": build / "no_volume.iso",
            "odd": build / "odd.iso",
            "pregap": build / "pregap.bin",
        }
        cls.images["cooked"].write_bytes(cooked_image())
        cls.images["raw1"].write_bytes(raw_image(1))
        cls.images["raw2"].write_bytes(raw_image(2))
        cls.images["pregap"].write_bytes(bytes(150 * 2352) + raw_image(1))
        cls.images["short"].write_bytes(cooked_image()[: 10 * 2048])
        cls.images["no_volume"].write_bytes(bytes(SECTORS * 2048))
        cls.images["odd"].write_bytes(cooked_image() + b"x")

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_scenario(self, name, image="cooked"):
        result = subprocess.run([str(self.program), name, str(self.images[image])], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    READ = ["open 0, 40 sectors", "read one 1, matches 1", "read three 1, matches 1 1 1",
            "volume descriptor 1, matches 1", "error 0", "last sector 1 matches 1", "zero sectors 1"]

    def test_reads_from_a_cooked_image(self):
        self.assertEqual(self.run_scenario("read", "cooked"), self.READ)

    def test_reads_the_same_data_from_a_raw_mode_1_image(self):
        self.assertEqual(self.run_scenario("read", "raw1"), self.READ)

    def test_reads_the_same_data_from_a_raw_mode_2_image(self):
        self.assertEqual(self.run_scenario("read", "raw2"), self.READ)

    def test_reads_a_raw_image_that_keeps_its_150_sector_pregap(self):
        self.assertEqual(self.run_scenario("read", "pregap"), self.READ)

    def test_a_read_past_the_end_fails_and_says_why(self):
        self.assertEqual(self.run_scenario("past_the_end"), [
            "two from the last 0 error 32", "beyond 0 error 32", "wrapping 0", "null buffer 0",
            "a good read clears the error 1 error 0"])

    def test_with_no_disc_reads_fail_and_the_disc_type_is_unknown(self):
        self.assertEqual(self.run_scenario("no_disc"), [
            "read 0 error 31", "disk type -1 ready 6 sectors 0", "disk type 14 ready 2",
            "closed again: type -1 read 0"])

    def test_a_bad_image_is_refused_and_the_open_disc_stays(self):
        self.assertEqual(self.run_scenario("bad_images"), [
            "open a good one 0", "missing -1 null -1", "the disc stays open: read 1"])

    def test_images_that_are_not_discs_are_refused(self):
        for name in ("short", "no_volume", "odd"):
            with self.subTest(image=name):
                self.assertEqual(self.run_scenario("rejects", name), ["open -1"])

    def test_the_other_calls_and_the_address_named_aliases(self):
        self.assertEqual(self.run_scenario("calls"), [
            "sync 0 0", "break 1 mmode 1 read position 0", "alias read 1 matches 1", "alias sync 0 0"])

    def test_the_games_read_loop_and_the_sum_it_checks_over_a_sector(self):
        expected = (~zlib.crc32(sector_data(21))) & 0xFFFFFFFF
        self.assertEqual(self.run_scenario("game_read_loop"), [
            "accepted 1 after 0 tries, completed 1", "sum %08x" % expected])


if __name__ == "__main__":
    unittest.main()

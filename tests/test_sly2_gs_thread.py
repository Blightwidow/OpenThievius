# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the software GS on its own thread (port/sly2/host/gs_thread.cpp)."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <thread>
#include "gs_thread.h"
using namespace sly2::host;

// a packet of register writes: PRIM, RGBAQ, then the two corners of a sprite over one pixel
static void Sprite(GsThread &gs, uint32_t colour, int x) {
    const uint64_t packet[] = {4ull | 1ull << 15 | 1ull << 60, 0xE, 6, 0, colour, 1, uint64_t(x * 16), 5, uint64_t((x + 1) * 16) | 16ull << 16, 5};
    gs.gif(packet, sizeof packet);
}

int main(int argc, char **argv) {
    const int count = atoi(argv[1]);
    GsThread gs;
    const uint64_t setup[] = {6ull | 1ull << 15 | 1ull << 60, 0xE, 1, 0x1A, 63ull << 16 | 63ull << 48, 0x40, 1ull << 16 | 1ull << 17, 0x47,
                              0x40, 0x4E, 1, 0x46, 1ull << 16, 0x4C};
    gs.gif(setup, sizeof setup);
    for (int index = 1; index <= count; ++index) Sprite(gs, uint32_t(index), index % 4);
    if (argc > 2) {  // without a finish, the thread draws what it was handed
        gs.hand_over();
        for (bool drawn = false; !drawn; std::this_thread::yield()) gs.with([&](SoftwareGs &there) { drawn = there.primitives() == uint64_t(count); });
    } else {
        gs.finish();
    }
    gs.with([&](SoftwareGs &drawn) {
        for (int x = 0; x < 4; ++x) printf("%u ", drawn.peek(0, 1, 0, x, 0));
        printf("%llu\n", (unsigned long long)drawn.primitives());
    });
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class GsThreadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        source = Path(cls.directory.name) / "program.cpp"
        source.write_text(PROGRAM)
        cls.program = Path(cls.directory.name) / "program"
        done = subprocess.run(["clang++", "-std=c++20", "-O1", "-w", "-I", str(HOST), "-I", str(ROOT / "port"), "-I", str(ROOT / "port" / "common"), str(source),
                               str(HOST / "gs_thread.cpp"), str(HOST / "software_gs.cpp"), str(HOST / "texture_check.cpp"), str(ROOT / "port" / "common" / "parallel.cpp"), "-o", str(cls.program)],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def output(self, count, *more):
        finished = subprocess.run([str(self.program), str(count), *more], capture_output=True, text=True, timeout=60)
        self.assertEqual(finished.returncode, 0, finished.stderr)
        return finished.stdout.split()

    def test_finish_returns_once_every_packet_is_drawn(self):
        self.assertEqual(self.output(3), ["0", "1", "2", "3", "3"])

    def test_what_is_handed_over_is_drawn_without_a_finish(self):
        self.assertEqual(self.output(3, "hand over"), ["0", "1", "2", "3", "3"])

    def test_packets_are_drawn_in_their_order(self):
        self.assertEqual(self.output(20000), ["20000", "19997", "19998", "19999", "20000"])


if __name__ == "__main__":
    unittest.main()

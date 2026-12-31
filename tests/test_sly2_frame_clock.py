# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the length of a frame on the game's clock (port/sly2/host/include/sly2_host_frame_clock.h)."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent / "port" / "sly2" / "host" / "include"
# The checks run in the compiler: the header's functions are inline ones for the game's older C++, and constant expressions here.
CHECKS = r"""
#define inline constexpr
#include "sly2_host_frame_clock.h"
#undef inline

constexpr float kFrame = 1.0f / 60.0f;

// what the clock counts for 600 frames that take these milliseconds in turn, in milliseconds
constexpr float counted(float first, float second) {
    float ahead = 0, total = 0;
    for (int frame = 0; frame < 600; ++frame)
        total += sly2_host_frame_seconds((frame % 2 ? second : first) / 1000, kFrame, 2 * kFrame, &ahead);
    return total * 1000;
}
constexpr bool near(float value, float wanted) { return value > wanted - 30 && value < wanted + 30; }
constexpr float alone(float seconds) { float ahead = 0; return sly2_host_frame_seconds(seconds, kFrame, 2 * kFrame, &ahead); }

static_assert(near(counted(20.0f, 13.34f), 10000), "frames that begin late and early count as the time that passed");
static_assert(near(counted(13.34f, 20.0f), 10000), "in either order");
static_assert(near(counted(25.0f, 25.0f), 15000), "slow frames count as they are");
static_assert(alone(0.001f) == kFrame, "a frame counts a sixtieth at least");
static_assert(alone(1.0f) == 2 * kFrame, "and two at most");
static_assert(near(counted(8.0f, 8.0f), 10000), "a game faster than its frames counts each as a sixtieth");
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class FrameClockTest(unittest.TestCase):
    def test_the_clock_counts_the_time_that_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "checks.cpp"
            source.write_text(CHECKS)
            done = subprocess.run(["clang++", "-std=c++20", "-fsyntax-only", "-I", str(HOST), str(source)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()

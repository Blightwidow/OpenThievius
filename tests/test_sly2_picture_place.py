# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the place of the game's picture in a window (port/sly2/host/picture_place.h)."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent / "port" / "sly2" / "host"
CHECKS = r"""
#include "picture_place.h"
using sly2::host::PicturePlace;
using sly2::host::place_picture;
constexpr bool same(PicturePlace place, int left, int bottom, int right, int top) {
    return place.left == left && place.bottom == bottom && place.right == right && place.top == top;
}
static_assert(same(place_picture(640, 480), 0, 0, 640, 480), "a 4:3 window is filled");
static_assert(same(place_picture(1280, 800), 107, 0, 1173, 800), "a wide display has black beside the picture");
static_assert(same(place_picture(1920, 1080), 240, 0, 1680, 1080), "a wider one has more");
static_assert(same(place_picture(600, 800), 0, 175, 600, 625), "a tall window has black above and below");
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class PicturePlaceTest(unittest.TestCase):
    def test_the_picture_keeps_its_shape_in_the_middle_of_any_window(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "checks.cpp"
            source.write_text(CHECKS)
            done = subprocess.run(["clang++", "-std=c++20", "-fsyntax-only", "-I", str(HOST), str(source)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the sweep of Sly 2's levels (port/tools/level_sweep.py): what it types into the game and what it reads out of its log."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))

import level_sweep  # noqa: E402


class LevelSweepTest(unittest.TestCase):
    def test_the_script_goes_to_the_level_once(self):
        self.assertEqual([line for line in level_sweep.input_script(7).splitlines() if "level" in line], ["400 1 level 7"])

    def test_the_script_starts_a_task_after_the_level(self):
        self.assertIn("900 1 restart 2810", level_sweep.input_script(17, 2810).splitlines())

    def test_a_fault_is_told_once(self):
        log = "play: level 7\ntexture: 8x8 at block 0x1000\ntexture: 8x8 at block 0x1000\n[warn] GPU GS: a thing\n"
        self.assertEqual(level_sweep.faults(log), ["texture: 8x8 at block 0x1000", "[warn] GPU GS: a thing"])

    def test_a_picture_the_game_drew_is_no_fault(self):
        self.assertEqual(level_sweep.faults("texture: (a picture the game drew: block 0, format 0)\nsly2: option offset 0x4 names no member\n"), [])


if __name__ == "__main__":
    unittest.main()

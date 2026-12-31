# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the controller script of the Sly 2 program (port/sly2/host/input_script.cpp)."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = r"""
#include <cstdio>
#include <cstdlib>
#include "input_script.h"
int main(int count, char **arguments) {
    sly2::host::InputScript script;
    std::string error;
    if (!script.parse(arguments[1], error)) { std::printf("%s\n", error.c_str()); return 0; }
    bool still_there = true;
    bool opened = false;  // the task 1703, from the third read on
    script.set_action([](const std::string& name, const std::array<float, 3>& numbers) {
        std::printf("%s %g %g %g\n", name.c_str(), numbers[0], numbers[1], numbers[2]);
    });
    script.set_task_opened([&](int task) { return task == 1703 && opened; });
    // the object 9 stands ahead of the player's path, and goes away at the fifth read; the nearest guard is beside the path
    script.set_find([&](int object, float& x, float& y) {
        x = object == 9 ? 4 : 100, y = 200;
        return object == sly2::host::InputScript::kNearestGuard || (object == 9 && still_there);
    });
    // the player walks along the first axis, a unit each time the controller is read, up to a wall at 1000, and the camera looks along the second
    for (int index = 2; index < count; index++) {
        const int read = std::atoi(arguments[index]);
        still_there = read < 5;
        opened = read >= 3;
        const auto pad = script.pad(read, {true, static_cast<float>(read < 1000 ? read : 1000), 0, 0, 5});
        std::printf("%04x cross %d stick %d %d camera %d %d\n", 0xFFFF & ~pad.buttons, pad.pressure[6], pad.left_x, pad.left_y, pad.right_x, pad.right_y);
    }
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class InputScriptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        (cls.build / "program.cpp").write_text(PROGRAM)
        done = subprocess.run(["clang++", "-std=c++20", "-w", "-I", str(ROOT / "port" / "sly2" / "host"), "-I", str(ROOT / "port"),
                               str(cls.build / "program.cpp"), str(ROOT / "port" / "sly2" / "host" / "input_script.cpp"),
                               str(ROOT / "port" / "platform" / "pad.cpp"), "-o", str(cls.build / "program")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_script(self, text, *reads):
        done = subprocess.run([str(self.build / "program"), text, *map(str, reads)], capture_output=True, text=True, timeout=20)
        return done.stdout.splitlines()

    def test_a_button_is_held_for_its_reads_only(self):
        self.assertEqual(self.run_script("# confirm\n10 2 cross\n", 9, 10, 11, 12),
                         ["0000 cross 0 stick 128 128 camera 128 128", "4000 cross 255 stick 128 128 camera 128 128",
                          "4000 cross 255 stick 128 128 camera 128 128", "0000 cross 0 stick 128 128 camera 128 128"])

    def test_a_chase_pushes_the_stick_towards_the_object(self):
        self.assertEqual(self.run_script("0 90 chase 9", 4), ["0000 cross 0 stick 128 1 camera 128 128"])

    def test_a_chase_ends_when_the_object_is_gone(self):
        self.assertEqual(self.run_script("0 90 chase 9\nthen 9 cross", 4, 5)[1], "4000 cross 255 stick 128 128 camera 128 128")

    def test_a_chase_rests_near_the_object_and_goes_on(self):
        self.assertEqual(self.run_script("0 90 chase guard within 500 cross", 10), ["4000 cross 255 stick 128 128 camera 128 128"])

    def test_a_chase_goes_sideways_when_the_player_is_stuck(self):
        pushes = [line.split()[4:6] for line in self.run_script("1000 900 chase guard", 1000, 1050, 1095, 1141, 1300)]
        self.assertEqual(pushes[0], pushes[1])
        self.assertNotEqual(pushes[1], pushes[2])
        self.assertEqual(pushes[0], pushes[3])
        self.assertNotIn(pushes[4], (pushes[0], pushes[2]))  # the other side this time

    def test_advance_acts_again_while_its_line_lasts(self):
        self.assertEqual(len([line for line in self.run_script("10 400 advance", 10, 11, 369, 370, 371, 410, 730) if line.startswith("advance")]), 2)

    def test_a_chase_needs_an_object(self):
        self.assertEqual(self.run_script("0 9 chase cross"), ["line 1: chase needs the number of an object, or guard"])

    def test_a_tapped_button_is_let_go_between_presses(self):
        self.assertEqual([line.split()[0] for line in self.run_script("0 90 tap cross", 0, 3, 4, 19, 20)], ["4000", "4000", "0000", "0000", "4000"])

    def test_lines_that_overlap_are_held_together(self):
        self.assertEqual(self.run_script("0 9 stick 128 0\n4 1 start camera 255 1", 4), ["0008 cross 0 stick 128 0 camera 255 1"])

    def test_an_unknown_button_is_named_with_its_line(self):
        self.assertEqual(self.run_script("0 1 cross\n1 1 jump"), ["line 2: no button is called jump"])

    def test_a_line_that_follows_starts_when_the_one_before_it_ends(self):
        lines = self.run_script("1 2 cross\nthen 1 start\nthen 1 select\n", *range(6))
        self.assertEqual([line[:4] for line in lines], ["0000", "4000", "4000", "0008", "0001", "0000"])

    def test_goto_pushes_the_stick_as_the_camera_sees_the_way(self):
        lines = self.run_script("0 9 goto 100 0\n", 0)
        self.assertEqual(lines, ["0000 cross 0 stick 255 128 camera 128 128"])

    def test_a_way_ahead_of_the_camera_is_stick_up(self):
        lines = self.run_script("0 9 goto 0 100\n", 0)
        self.assertEqual(lines, ["0000 cross 0 stick 128 1 camera 128 128"])

    def test_the_line_after_a_goto_starts_on_arrival(self):
        lines = self.run_script("0 900 goto 10 0 within 7\nthen 1 cross\n", 0, 1, 2, 3, 4)
        self.assertEqual([line[:4] for line in lines], ["0000", "0000", "0000", "4000", "0000"])

    def test_a_change_of_the_game_is_made_once(self):
        lines = self.run_script("1 1 place 1 2 3\nthen 1 enter 118395\nthen 5 restart 1696\n", *range(5))
        self.assertEqual([line for line in lines if "stick" not in line], ["place 1 2 3", "enter 118395 0 0", "restart 1696 0 0"])

    def test_the_line_after_an_await_starts_when_the_task_opens(self):
        lines = self.run_script("0 900 await 1703\nthen 1 cross\n", *range(6))
        self.assertEqual([line[:4] for line in lines], ["0000", "0000", "0000", "4000", "0000", "0000"])

    def test_an_await_of_another_task_ends_with_its_duration(self):
        lines = self.run_script("0 5 await 1705\nthen 1 cross\n", *range(6))
        self.assertEqual([line[:4] for line in lines], ["0000", "0000", "0000", "0000", "0000", "4000"])

    def test_then_needs_a_line_before_it(self):
        self.assertEqual(self.run_script("then 1 cross"), ["line 1: then needs a line before it"])


if __name__ == "__main__":
    unittest.main()

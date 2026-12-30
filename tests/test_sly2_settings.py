# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the port's own settings (port/sly2/host/settings.cpp)."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent / "port" / "sly2" / "host"
PROGRAM = """
#include "settings.h"
#include <cstdio>
extern "C" float sly2_host_camera_pan_sign(void);
int main(int count, char **arguments) {
    sly2::host::open_settings(arguments[1]);
    if (count > 2) {
        sly2::host::settings().camera_reversed = true;
        return !sly2::host::store_settings();
    }
    std::printf("%g", sly2_host_camera_pan_sign());
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class SettingsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        source = self.folder / "program.cpp"
        source.write_text(PROGRAM)
        subprocess.run(["clang++", "-std=c++20", "-I", str(HOST), str(source), str(HOST / "settings.cpp"), "-o", str(self.folder / "program")],
                       check=True)
        self.file = self.folder / "new" / "settings.txt"

    def run_program(self, *arguments):
        return subprocess.run([str(self.folder / "program"), str(self.file), *arguments], capture_output=True, text=True, check=True).stdout

    def test_the_camera_turns_as_the_game_has_it_without_a_file(self):
        self.assertEqual(self.run_program(), "1")

    def test_a_reversed_camera_is_still_reversed_in_the_next_run(self):
        self.run_program("reverse")
        self.assertEqual(self.run_program(), "-1")


if __name__ == "__main__":
    unittest.main()

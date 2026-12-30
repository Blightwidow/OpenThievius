# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the folder of the saves and settings when none is named (port/sly2/host/data_folder.h)."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent / "port" / "sly2" / "host"
PROGRAM = """
#include "data_folder.h"
#include <cstdio>
int main() { std::puts(sly2::host::default_data_folder().c_str()); }
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class DataFolderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.program = Path(cls.directory.name) / "program"
        source = Path(cls.directory.name) / "program.cpp"
        source.write_text(PROGRAM)
        subprocess.run(["clang++", "-std=c++20", "-I", str(HOST), str(source), "-o", str(cls.program)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def folder(self, environment):
        return subprocess.run([str(self.program)], env=environment, capture_output=True, text=True, check=True).stdout.strip()

    def test_the_folder_is_in_the_place_the_system_keeps_program_data(self):
        expected = "/home/player/.local/share/openthievius/sly2"
        if sys.platform == "darwin":
            expected = "/home/player/Library/Application Support/OpenThievius/sly2"
        self.assertEqual(self.folder({"HOME": "/home/player"}), expected)

    def test_there_is_none_without_a_home(self):
        self.assertEqual(self.folder({}), "")


if __name__ == "__main__":
    unittest.main()

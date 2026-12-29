# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for port/tools/split_globals.py: numbers that retail keeps side by side are one object on a host too."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import split_globals  # noqa: E402

DATA = """// data-ok: retail's bytes at 0X1000
float g_range = 0.0f;

// data-ok: retail's bytes at 0X1004
unsigned int g_after = 0x3f800000;

// data-ok: retail's bytes at 0X100C
float g_far = 2.0f;
"""
UNIT = "struct LM { float low; float high; };\nextern LM g_range;\nextern float g_far;\n"


class SplitGlobalsTest(unittest.TestCase):
    def test_only_a_name_declared_larger_than_a_word_is_found(self):
        self.assertEqual(split_globals.names_of_larger_objects([UNIT]), {"g_range"})

    def test_a_volatile_word_is_not_a_larger_object(self):
        self.assertEqual(split_globals.names_of_larger_objects(["extern volatile s32 g_word;\n"]), set())

    def test_a_run_ends_at_a_gap(self):
        text, _ = split_globals.join_split_globals(DATA, {"g_range"})
        self.assertIn("float g_far = 2.0f;", text)

    def test_a_file_without_a_split_object_stays_as_it_is(self):
        self.assertEqual(split_globals.join_split_globals(DATA, set()), (DATA, []))

    def test_the_rest_of_an_object_is_brought_from_the_next_file(self):
        head, tail = DATA.split("\n\n", 1)
        files = {"head": head + "\n", "tail": tail}
        split_globals.bring_neighbours(files, {"g_range"})
        self.assertIn("unsigned int g_after = 0x3f800000;", files["head"])

    @unittest.skipUnless(shutil.which("clang++"), "needs clang++")
    def test_the_unit_reads_both_numbers(self):
        text, _ = split_globals.join_split_globals(DATA, {"g_range"})
        with tempfile.TemporaryDirectory() as directory:
            build = Path(directory)
            (build / "data.cpp").write_text(text)
            (build / "main.cpp").write_text('#include <stdio.h>\n%sextern unsigned int g_after;\n'
                                            'int main() { printf("%%g %%g %%x %%g", g_range.low, g_range.high, g_after, g_far); }\n' % UNIT)
            subprocess.run(["clang++", "-std=gnu++98", "-w", str(build / "data.cpp"), str(build / "main.cpp"), "-o", str(build / "program")], check=True)
            shown = subprocess.run([str(build / "program")], capture_output=True, text=True).stdout
        self.assertEqual(shown, "0 1 3f800000 2")


if __name__ == "__main__":
    unittest.main()

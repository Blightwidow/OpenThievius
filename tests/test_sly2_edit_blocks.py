# SPDX-License-Identifier: AGPL-3.0-or-later
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))
import sly2_edit_blocks  # noqa: E402


def applied(original, edits):
    for pattern, replacement, count in edits:
        assert len(re.findall(pattern, original)) == count
        original = re.sub(pattern, replacement, original)
    return original


class EditBlocks(unittest.TestCase):
    def round_trip(self, original, resolved):
        with tempfile.TemporaryDirectory() as directory:
            sly2_edit_blocks.write("a/b.cpp", original, resolved, directory)
            return applied(original, sly2_edit_blocks.load(directory).get("a/b.cpp", []))

    def test_repeated_lines_are_told_apart_by_context(self):
        original = "f() {\n    x;\n}\ng() {\n    x;\n}\n"
        resolved = "f() {\n    x;\n}\ng() {\n    y;\n}\n"
        self.assertEqual(self.round_trip(original, resolved), resolved)

    def test_insertion_and_backslashes_survive(self):
        original = "a\nb\n"
        resolved = "a\n#define N '\\n'\nb\nc\n"
        self.assertEqual(self.round_trip(original, resolved), resolved)

    def test_no_difference_still_overrides_with_no_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            sly2_edit_blocks.write("a/b.cpp", "a\n", "a\n", directory)
            self.assertEqual(sly2_edit_blocks.load(directory), {"a/b.cpp": []})


if __name__ == "__main__":
    unittest.main()

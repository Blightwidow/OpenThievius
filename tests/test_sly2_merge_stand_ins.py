# SPDX-License-Identifier: AGPL-3.0-or-later
"""Globals the decompilation reads under two names get one storage in the host build (port/tools/sly2_host_build.py)."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "port" / "tools"))

import sly2_host_build  # noqa: E402


class MergeStandInsTest(unittest.TestCase):
    ADDRESSES = {"g_count": 0x3DCFE8}

    def merge(self, names, defined=()):
        with tempfile.TemporaryDirectory() as directory:
            stubs = Path(directory) / "stubs.c"
            stubs.write_text("".join("unsigned char %s[16];\n" % name for name in names))
            pairs = sly2_host_build.merge_stand_ins(stubs, self.ADDRESSES, set(defined))
            return pairs, stubs.read_text().splitlines()

    def test_the_real_name_is_kept(self):
        self.assertEqual(self.merge(["D_003DCFE8", "g_count"]), ([("D_003DCFE8", "g_count")], ["unsigned char g_count[16];"]))

    def test_a_defined_name_takes_the_stand_in(self):
        self.assertEqual(self.merge(["g_count"], defined=["D_003DCFE8"]), ([("g_count", "D_003DCFE8")], [""]))

    def test_other_addresses_stay_apart(self):
        self.assertEqual(self.merge(["D_003DCFEC", "g_count"])[0], [])


if __name__ == "__main__":
    unittest.main()

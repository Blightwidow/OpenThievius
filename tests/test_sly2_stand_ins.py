# SPDX-License-Identifier: AGPL-3.0-or-later
"""The room the host build gives the zero-filled stand-ins of retail's globals."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "port" / "tools"))

import sly2_host_build


class StandInSizes(unittest.TestCase):
    ADDRESSES = {"g_large": 0x300000, "g_small": 0x305400, "g_last": 0x305410}

    def sizes(self, *names):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "stubs.c"
            path.write_text("".join("unsigned char %s[0x1000];\n" % name for name in names))
            grown = sly2_host_build.size_stand_ins(path, self.ADDRESSES)
            return grown, path.read_text()

    def test_a_global_larger_than_a_stand_in_gets_twice_its_retail_room(self):
        self.assertEqual(self.sizes("g_large"), (["g_large"], "unsigned char g_large[0xA800];\n"))

    def test_a_small_global_keeps_the_usual_room(self):
        self.assertEqual(self.sizes("g_small"), ([], "unsigned char g_small[0x1000];\n"))

    def test_a_global_nothing_follows_keeps_the_usual_room(self):
        self.assertEqual(self.sizes("g_last"), ([], "unsigned char g_last[0x1000];\n"))

    def test_a_name_that_carries_its_address_is_measured_from_it(self):
        self.assertEqual(self.sizes("B_00300400"), (["B_00300400"], "unsigned char B_00300400[0xA000];\n"))


if __name__ == "__main__":
    unittest.main()

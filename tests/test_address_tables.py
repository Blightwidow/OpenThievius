# SPDX-License-Identifier: AGPL-3.0-or-later
"""port/tools/address_tables.py: where the decompilation holds a retail address as a number."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))

import address_tables  # noqa: E402

MANIFEST = "address\tname\tsize\tfile\twhole_file\tsymbol\n0X1A7630\tfunc_001A7630\t608\ta.cpp\t\t\n0X150000\tKnown__Fv\t8\tb.cpp\t\t\n"
CALLS = "caller_address\tcaller\tcallees\tindirect\n0X1B2940\tfunc_001B2940\t\t0\n"
DATA = """// SPDX-License-Identifier: GPL-3.0-or-later
// a comment with 0x29a7a8 in it
unsigned int D_002BE320[2] = {0x29a7a8, 0x2a28e8};
unsigned int D_0029A7A8[2] = {1, 2};
void *D_002BFCE0[3] = {(void *)Name, (void *)0x1a7630, (void *)0x1b2940};
float D_002C0000[2] = {0x41C80000, 0x3F800000};
unsigned int D_002C0100[3] = {0x1FE000, 0x41C80000, 5};
"""


class AddressTablesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        source = Path(cls.directory.name)
        (source / "src" / "data").mkdir(parents=True)
        (source / "config" / "us").mkdir(parents=True)
        (source / "src" / "MANIFEST.tsv").write_text(MANIFEST)
        (source / "config" / "us" / "calls.tsv").write_text(CALLS)
        (source / "src" / "data" / "x.cpp").write_text(DATA)
        cls.hits = address_tables.scan(source)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def hit(self, value):
        return next(hit for hit in self.hits if hit.value == value)

    def test_a_table_entry_that_is_the_address_of_a_defined_symbol_is_data(self):
        self.assertEqual((self.hit(0x29A7A8).kind, self.hit(0x29A7A8).target, self.hit(0x29A7A8).detail), ("table", "data", "D_0029A7A8"))

    def test_an_address_no_symbol_starts_at_is_undefined(self):
        self.assertEqual((self.hit(0x2A28E8).target, self.hit(0x2A28E8).owner), ("undefined", "D_002BE320"))

    def test_a_cast_of_a_function_address_names_the_function_matched_or_not(self):
        self.assertEqual((self.hit(0x1A7630).kind, self.hit(0x1A7630).target, self.hit(0x1A7630).detail), ("cast", "function", "func_001A7630"))
        self.assertEqual(self.hit(0x1B2940).detail, "func_001B2940")  # an assembly function only calls.tsv lists

    def test_a_multiple_of_4_kib_is_round_not_undefined(self):
        self.assertEqual(self.hit(0x1FE000).target, "round")

    def test_float_tables_eight_digit_literals_and_comments_are_not_addresses(self):
        values = {hit.value for hit in self.hits}
        self.assertNotIn(0x41C800, values)
        self.assertEqual(sum(1 for hit in self.hits if hit.value == 0x29A7A8), 1)  # the one in the comment is not counted


if __name__ == "__main__":
    unittest.main()

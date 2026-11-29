# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for port/tools/width_debt.py. The unit tests need no Clang and no sister checkout."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import width_debt  # noqa: E402


class ClassifyTest(unittest.TestCase):
    def test_cast_from_pointer_to_smaller_integer(self):
        message = "cast from pointer to smaller type 'u32' loses information"
        self.assertEqual(width_debt.classify(message, None), width_debt.KIND_POINTER_TO_INT)

    def test_warning_flag_decides_when_the_message_is_unfamiliar(self):
        self.assertEqual(width_debt.classify("anything", "-Wint-to-pointer-cast"), width_debt.KIND_INT_TO_POINTER)
        self.assertEqual(width_debt.classify("anything", "-Wshorten-64-to-32"), width_debt.KIND_SHORTEN)

    def test_failed_size_check_is_layout(self):
        message = "'check_Player' declared as an array with a negative size"
        self.assertEqual(width_debt.classify(message, None), width_debt.KIND_LAYOUT)

    def test_negative_size_that_is_not_a_size_check_is_ignored(self):
        self.assertIsNone(width_debt.classify("'buffer' declared as an array with a negative size", None))

    def test_unrelated_diagnostic_is_ignored(self):
        self.assertIsNone(width_debt.classify("use of undeclared identifier 'x'", None))


class ParseDiagnosticsTest(unittest.TestCase):
    def test_keeps_width_diagnostics_with_their_location(self):
        stderr = (
            "src/main/a.cpp:12:5: warning: cast to pointer from integer of different size "
            "[-Wint-to-pointer-cast]\n"
            "src/main/a.cpp:20:1: error: use of undeclared identifier 'x'\n"
            "include/b.h:7:1: error: 'check_Thing' declared as an array with a negative size\n"
        )
        self.assertEqual(
            [(path, line, kind) for path, line, kind, _ in width_debt.parse_diagnostics(stderr)],
            [("src/main/a.cpp", 12, width_debt.KIND_INT_TO_POINTER), ("include/b.h", 7, width_debt.KIND_LAYOUT)],
        )


class TextSearchTest(unittest.TestCase):
    def test_counts_raw_offset_reads_and_the_pointers_among_them(self):
        text = (
            "int a = *(int *)(self + 0x10);\n"
            "Node* b = *(Node **)((char *)self + 0x20);\n"
            "u32 c = *(volatile u32*)0x10002010;\n"
        )
        self.assertEqual(width_debt.raw_offset_reads(text), (2, 1))

    def test_comments_do_not_count(self):
        text = "// int a = *(int *)(self + 0x10);\n/* *(int *)(p + 0x4) */\n"
        self.assertEqual(width_debt.raw_offset_reads(text), (0, 0))

    def test_without_comments_keeps_line_numbers(self):
        text = "a\n/* x\ny */\nb\n"
        self.assertEqual(width_debt.without_comments(text).count("\n"), text.count("\n"))

    def test_counts_lines_with_uncached_aliases_but_not_comments(self):
        text = "p = (T*)((u32)q | 0x20000000);\n// 0x30000000\nr = 0x70000000;\n"
        self.assertEqual(width_debt.count_lines(width_debt.UNCACHED_ALIAS, text), 2)

    def test_directory_groups_src_by_subdirectory_and_headers_together(self):
        self.assertEqual(width_debt.directory_of("src/main/player.cpp"), "src/main")
        self.assertEqual(width_debt.directory_of("include/player.h"), "include")


class WidenTest(unittest.TestCase):
    NARROW = "typedef s32 sptr;\ntypedef u32 uptr;\n"
    CHOOSING = ("#if defined(__SIZEOF_POINTER__) && __SIZEOF_POINTER__ > 4\n"
                "typedef __INTPTR_TYPE__ sptr;\ntypedef __UINTPTR_TYPE__ uptr;\n#else\n"
                + NARROW + "#endif\n")

    def widen(self, header):
        with tempfile.TemporaryDirectory() as mirror:
            path = Path(mirror) / "include" / "common.h"
            path.parent.mkdir()
            path.write_text("a\n" + header + "b\n")
            width_debt.widen_address_integers(mirror)
            return path.read_text()

    def test_widens_the_unguarded_typedefs(self):
        self.assertEqual(self.widen(self.NARROW), "a\ntypedef long sptr;\ntypedef unsigned long uptr;\nb\n")

    def test_widens_the_typedefs_that_choose_by_pointer_size(self):
        self.assertEqual(self.widen(self.CHOOSING), "a\ntypedef long sptr;\ntypedef unsigned long uptr;\nb\n")

    def test_refuses_a_header_it_does_not_know(self):
        with self.assertRaises(SystemExit):
            self.widen("typedef int sptr;\n")


@unittest.skipUnless(shutil.which("clang") and (ROOT.parent / "sly1-decomp" / "tools" / "modern_check.py").exists(),
                     "needs Clang and a sly1-decomp checkout beside this one")
class MeasurementTest(unittest.TestCase):
    def test_widening_the_address_integers_never_adds_sites(self):
        debt, unit_count, _ = width_debt.width_debt(ROOT.parent / "sly1-decomp")
        self.assertGreater(unit_count, 0)
        self.assertLessEqual(len(debt["pointer-wide"]), len(debt["as is"]))


if __name__ == "__main__":
    unittest.main()

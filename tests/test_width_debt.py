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


class LayoutCauseTest(unittest.TestCase):
    def test_a_right_size_is_not_a_failure(self):
        self.assertIsNone(width_debt.layout_cause(0x40, 0x40, 0x40, False))

    def test_a_class_with_virtuals_is_polymorphic_first(self):
        self.assertEqual(width_debt.layout_cause(0x40, 0x40, 0x48, True), width_debt.CAUSE_POLYMORPHIC)

    def test_right_on_i386_and_wrong_on_x86_64_is_pointer_width(self):
        self.assertEqual(width_debt.layout_cause(0x40, 0x40, 0x48, False), width_debt.CAUSE_POINTER_WIDTH)

    def test_wrong_on_i386_too_is_other(self):
        self.assertEqual(width_debt.layout_cause(0x40, 0x3C, 0x48, False), width_debt.CAUSE_OTHER)

    def test_a_header_that_needs_its_includer_is_not_reliable(self):
        broken = "include/x.h:24:5: error: unknown type name 'PlacedObject'\n"
        failing_check = "include/x.h:30:35: error: 'check_X' declared as an array with a negative size\n"
        probe = "p.cpp:3:1: error: implicit instantiation of undefined template 'Size<8>'\n"
        self.assertTrue(width_debt.probe_is_reliable(failing_check + probe))
        self.assertFalse(width_debt.probe_is_reliable(broken + probe))

    def test_size_checks_are_read_from_a_header(self):
        with tempfile.TemporaryDirectory() as mirror:
            header = Path(mirror) / "include" / "thing.h"
            header.parent.mkdir()
            header.write_text("typedef char check_Thing[sizeof(Thing) == 0x20 ? 1 : -1];\n"
                              "typedef char check_Other[sizeof(Ns::Other) == 12 ? 1 : -1];\n")
            self.assertEqual(width_debt.layout_checks(mirror),
                             [("include/thing.h", [("Thing", 0x20), ("Ns::Other", 12)])])

    def test_size_checks_in_the_parenthesised_form_with_struct_types(self):
        with tempfile.TemporaryDirectory() as mirror:
            header = Path(mirror) / "include" / "act.h"
            header.parent.mkdir()
            header.write_text("typedef char check_ACT_size[(sizeof(struct ACT) == 0x1C) ? 1 : -1];\n"
                              "typedef char check_ACT2_x[((unsigned int)&((struct ACT2 *)0)->x == 0x70) ? 1 : -1];\n")
            self.assertEqual(width_debt.layout_checks(mirror), [("include/act.h", [("struct ACT", 0x1C)])])

    def test_probe_results_are_read_from_clang_errors(self):
        stderr = ("p.cpp:3:1: error: implicit instantiation of undefined template 'Size<72>'\n"
                  "p.cpp:4:1: error: implicit instantiation of undefined template 'Poly<false>'\n"
                  "p.cpp:5:1: error: implicit instantiation of undefined template 'Size<8>'\n"
                  "p.cpp:6:1: error: implicit instantiation of undefined template 'Poly<true>'\n")
        found = [(m.group("probe"), (int(m.group("line")) - width_debt.PROBE_FIRST_LINE) // 2, m.group("value"))
                 for m in width_debt.PROBE_RESULT.finditer(stderr)]
        self.assertEqual(found, [("Size", 0, "72"), ("Poly", 0, "false"), ("Size", 1, "8"), ("Poly", 1, "true")])


class LayoutAssertionTest(unittest.TestCase):
    def test_offset_and_size_check_macros_are_layout_assertions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "x.h"
            path.write_text("int a;\nSLY2_OFFSET_CHECK(SW, astring, 0x4644);\n"
                            "typedef char check_X_size[(sizeof(X) == 4) ? 1 : -1];\nuptr b = (uptr)p;\n")
            self.assertEqual([width_debt.is_layout_assertion(path, line) for line in (1, 2, 3, 4)],
                             [False, True, True, False])

    def test_a_missing_file_or_line_is_not_an_assertion(self):
        self.assertFalse(width_debt.is_layout_assertion(Path("/nonexistent/x.h"), 1))


class Sly2ProfileTest(unittest.TestCase):
    def make_checkout(self, directory):
        root = Path(directory)
        (root / "include").mkdir()
        (root / "include" / "types.h").write_text("typedef s32 sptr;\ntypedef u32 uptr;\n")
        for name in ("src/lo/a.c", "src/lo/b.cpp", "src/lo/c.s", "src/sdk/d.c"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("")
        return root

    def test_a_sly2_checkout_is_recognised_and_its_units_are_the_c_and_cpp_files(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = width_debt.load_project(self.make_checkout(directory))
            self.assertEqual(profile.units(), ["src/lo/a.c", "src/lo/b.cpp", "src/sdk/d.c"])
            self.assertEqual(profile.address_header, "include/types.h")

    def test_the_mirror_copies_include_and_src(self):
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as mirror:
            width_debt.load_project(self.make_checkout(directory)).mirror(mirror)
            self.assertTrue((Path(mirror) / "include" / "types.h").is_file())
            self.assertTrue((Path(mirror) / "src" / "lo" / "a.c").is_file())

    def test_a_directory_that_is_no_decompilation_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(SystemExit):
                width_debt.load_project(Path(directory))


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

    def test_widens_the_header_it_is_told_to(self):
        with tempfile.TemporaryDirectory() as mirror:
            path = Path(mirror) / "include" / "types.h"
            path.parent.mkdir()
            path.write_text(self.NARROW)
            width_debt.widen_address_integers(mirror, "include/types.h")
            self.assertEqual(path.read_text(), "typedef long sptr;\ntypedef unsigned long uptr;\n")

    def test_refuses_a_header_it_does_not_know(self):
        with self.assertRaises(SystemExit):
            self.widen("typedef int sptr;\n")


@unittest.skipUnless(shutil.which("clang"), "needs Clang")
class StagedMeasurementTest(unittest.TestCase):
    def test_reports_a_pointer_cast_that_only_fails_on_64_bit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "decomp"
            (source / "include").mkdir(parents=True)
            (source / "src" / "main").mkdir(parents=True)
            staged = root / "staged"
            (staged / "include").mkdir(parents=True)
            (staged / "main").mkdir()
            (staged / "main" / "thing.cpp").write_text("u32 Narrow(void* pointer) { return (u32)pointer; }\n"
                                                        "uptr Wide(void* pointer) { return (uptr)pointer; }\n")
            sites, unit_count = width_debt.staged_width_debt(staged, source, ROOT / "port")
        self.assertEqual(unit_count, 1)
        self.assertEqual(sites, [("main/thing.cpp", 1, width_debt.KIND_POINTER_TO_INT)])


@unittest.skipUnless(shutil.which("clang") and (ROOT.parent / "sly1-decomp" / "tools" / "modern_check.py").exists(),
                     "needs Clang and a sly1-decomp checkout beside this one")
class MeasurementTest(unittest.TestCase):
    def test_widening_the_address_integers_never_adds_sites(self):
        measurement = width_debt.width_debt(ROOT.parent / "sly1-decomp")
        self.assertGreater(measurement["units"], 0)
        self.assertLessEqual(len(measurement["debt"]["pointer-wide"]), len(measurement["debt"]["as is"]))
        self.assertIn(width_debt.CAUSE_POINTER_WIDTH, measurement["layout_causes"])


if __name__ == "__main__":
    unittest.main()

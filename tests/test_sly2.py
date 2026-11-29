# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for port/tools/sly2.py. They need no sister checkout."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import sly2  # noqa: E402


def unit(name, total_code, matched_code, total_functions, matched_functions, functions):
    return {"name": name, "functions": functions, "measures": {
        "total_code": str(total_code), "matched_code": str(matched_code),
        "total_functions": total_functions, "matched_functions": matched_functions}}


def report(with_data=True):
    measures = {"total_code": "300", "matched_code": "200", "matched_code_percent": 66.666,
                "total_functions": 3, "matched_functions": 1}
    if with_data:
        measures["matched_data_percent"] = 98.5
    return {"measures": measures, "categories": [
        {"id": "game", "name": "Game code", "measures": {
            "total_functions": 3, "matched_functions": 1, "total_code": "300", "matched_code_percent": 66.666}}],
        "units": [
            unit("a", 100, 100, 1, 1, [{"name": "F", "size": "100", "fuzzy_match_percent": 100.0}]),
            unit("b", 200, 100, 2, 0, [{"name": "G", "size": "150", "fuzzy_match_percent": 40.0},
                                       {"name": "H", "size": "50"}]),
        ]}


BLOCKERS = {"functions": 2, "bytes": 24, "kinds": {"vu": 1, "system": 1}}
ORIGINAL_DATA = {"bytes": 30, "rows": [{"name": "irx", "kind": "iop-modules", "bytes": 30}]}


class SummariseTest(unittest.TestCase):
    def summary(self, **overrides):
        return sly2.summarise("us", overrides.get("report", report()), BLOCKERS, ORIGINAL_DATA, overrides.get("drafts"), 5)

    def test_counts_matched_and_unmatched_functions_from_the_report_measures(self):
        summary = self.summary()
        self.assertEqual((summary["functions"], summary["matched_functions"], summary["unmatched_functions"]), (3, 1, 2))
        self.assertEqual((summary["code_bytes"], summary["unmatched_code_bytes"]), (300, 100))

    def test_separates_partial_functions_from_those_with_no_score(self):
        summary = self.summary()
        self.assertEqual((summary["matched_in_units"], summary["partial_in_units"], summary["functions_in_units"]), (1, 1, 3))

    def test_lists_units_with_unmatched_code_largest_first(self):
        gaps = self.summary()["largest_gaps"]
        self.assertEqual([(gap["unit"], gap["unmatched_bytes"], gap["unmatched_functions"]) for gap in gaps], [("b", 100, 2)])

    def test_blockers_and_original_data_come_from_their_own_files(self):
        summary = self.summary()
        self.assertEqual(summary["blockers"], {"functions": 2, "bytes": 24, "by_kind": {"vu": 1, "system": 1}})
        self.assertEqual(summary["original_data"]["bytes"], 30)

    def test_a_report_without_a_data_measure_says_so(self):
        self.assertIsNone(self.summary(report=report(with_data=False))["matched_data_percent"])

    def test_the_version_is_the_one_asked_for(self):
        self.assertEqual(sly2.summarise("eu", report(), BLOCKERS, ORIGINAL_DATA, None, 5)["version"], "eu")


class InputsTest(unittest.TestCase):
    def test_counts_drafts_without_the_header_row(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "nonmatching" / "MANIFEST.tsv"
            manifest.parent.mkdir()
            manifest.write_text("address\tname\tsize\tfile\tscore\n0x1\tA\t4\ta.c\t0\n0x2\tB\t4\tb.c\t3\n")
            self.assertEqual(sly2.draft_count(Path(directory)), 2)

    def test_no_manifest_means_no_count(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(sly2.draft_count(Path(directory)))

    def test_a_missing_report_is_refused_by_name(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(SystemExit):
                sly2.read_json(Path(directory) / "progress" / "us" / "report.json")

    def test_main_prints_the_status_of_a_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            progress = Path(directory) / "progress" / "us"
            progress.mkdir(parents=True)
            (progress / "report.json").write_text(json.dumps(report()))
            (progress / "blockers.json").write_text(json.dumps(BLOCKERS))
            (progress / "original_data.json").write_text(json.dumps(ORIGINAL_DATA))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(sly2.main(["status", "--source", directory, "--json"]), 0)
            self.assertEqual(json.loads(output.getvalue())["matched_functions"], 1)


def manifest_row(address, size, name="F", file="a/F.cpp"):
    return {"address": address, "name": name, "size": str(size), "file": file, "whole_file": "", "symbol": ""}


MANIFEST = [manifest_row("0X100", 4), manifest_row("0X200", 8), manifest_row("0X300", 16), manifest_row("0X400", 32)]
INLINE = [{"address": "0X200", "name": "G", "size": "8", "kind": "vu"},
          {"address": "0X999", "name": "H", "size": "8", "kind": "mmi"}]
BLOCKER_ROWS = [{"address": "0X400", "name": "K", "size": "32", "kind": "remnant"},
                {"address": "0X500", "name": "L", "size": "64", "kind": "vu"}]


class HostableTest(unittest.TestCase):
    def test_classifies_plain_helper_and_blocker_with_c(self):
        classes = [name for _, name in sly2.classify_functions(MANIFEST, INLINE, BLOCKER_ROWS)]
        self.assertEqual(classes, ["plain", "helper-vu", "plain", "blocker-with-c"])

    def test_addresses_compare_as_numbers_not_text(self):
        manifest = [manifest_row("0x00000200", 8)]
        self.assertEqual(sly2.classify_functions(manifest, INLINE, [])[0][1], "helper-vu")

    def test_summary_counts_functions_and_bytes_per_class(self):
        summary = sly2.summarise_hostable(MANIFEST, INLINE, BLOCKER_ROWS, {})
        self.assertEqual(summary["classes"]["plain"], {"functions": 2, "bytes": 20})
        self.assertEqual(summary["classes"]["helper-vu"], {"functions": 1, "bytes": 8})
        self.assertEqual(summary["matched_bytes"], 60)

    def test_helper_functions_not_matched_yet_are_counted_apart(self):
        self.assertEqual(sly2.summarise_hostable(MANIFEST, INLINE, BLOCKER_ROWS, {})["unmatched_needing_helpers"], 1)

    def test_blockers_are_counted_by_kind(self):
        summary = sly2.summarise_hostable(MANIFEST, INLINE, BLOCKER_ROWS, {})
        self.assertEqual((summary["blockers"], summary["blocker_kinds"]), (2, {"remnant": 1, "vu": 1}))

    def test_helper_headers_are_counted_by_their_static_inline_functions(self):
        with tempfile.TemporaryDirectory() as directory:
            header = Path(directory) / "include" / "ps2inline.h"
            header.parent.mkdir()
            header.write_text("static inline float A(void) {}\n  static inline x\nstatic inline u32 B(void) {}\n")
            self.assertEqual(sly2.count_helper_functions(Path(directory)), {"include/ps2inline.h": 2})

    def test_the_classified_list_is_written_as_tsv(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "out.tsv"
            sly2.write_classified(path, sly2.classify_functions(MANIFEST, INLINE, BLOCKER_ROWS))
            lines = path.read_text().splitlines()
        self.assertEqual(lines[0], "address\tname\tsize\tfile\tclass")
        self.assertEqual(lines[2], "0X200\tF\t8\ta/F.cpp\thelper-vu")


class ServicesTest(unittest.TestCase):
    HEADER = ("extern \"C\" {\nint CreateSema(void *param);\nuint64_t TickReadCount(void);\nvoid FlushCache(int mode);\n"
              "int sly2_host_adopt_main_thread(int priority);\ntypedef struct X { int a; } X;\n}\n")

    def test_service_names_come_from_the_header_without_the_ports_own_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            header = Path(directory) / "kernel.h"
            header.write_text(self.HEADER)
            self.assertEqual(sly2.host_service_names(header), {"CreateSema", "TickReadCount", "FlushCache"})

    def test_the_real_kernel_header_names_the_calls_the_game_uses_most(self):
        names = sly2.host_service_names()
        self.assertTrue({"SignalSema", "WaitSema", "PollSema", "CreateSema", "CreateThread", "FlushCache"} <= names)

    def test_the_sdk_services_header_is_read_too(self):
        names = sly2.host_service_names()
        self.assertTrue({"sceSifSetDma", "GetOsdConfigParam", "GsPutIMR", "SetGsCrt", "_Exit"} <= names)
        self.assertFalse(any(name.startswith("sly2_host_") for name in names))

    def test_coverage_counts_mentioning_files_and_marks_what_the_host_has(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "src" / "a").mkdir(parents=True)
            (source / "src" / "a" / "x.c").write_text("void f(void) { SignalSema(1); WaitSema(2); }\n")
            (source / "src" / "a" / "y.cpp").write_text("void g() { SignalSema(3); func_00239450(); }\n")
            blockers = [{"address": "0X1", "name": "SignalSema", "size": "16", "kind": "system"},
                        {"address": "0X2", "name": "WaitSema", "size": "16", "kind": "system"},
                        {"address": "0X3", "name": "func_00239450", "size": "80", "kind": "system"},
                        {"address": "0X4", "name": "Unused", "size": "16", "kind": "system"},
                        {"address": "0X5", "name": "Elsewhere", "size": "16", "kind": "vu"}]
            rows = sly2.service_coverage(source, blockers, {"SignalSema"})
        self.assertEqual([(row["name"], row["files"], row["implemented"]) for row in rows],
                         [("SignalSema", 2, True), ("WaitSema", 1, False), ("func_00239450", 1, False), ("Unused", 0, False)])
        summary = sly2.summarise_services(rows, 5)
        self.assertEqual((summary["system_blockers"], summary["referenced"], summary["implemented"],
                          summary["not_referenced"]), (4, 3, 1, 1))
        self.assertEqual([row["name"] for row in summary["missing_named"]], ["WaitSema"])
        self.assertEqual([row["name"] for row in summary["missing_unnamed"]], ["func_00239450"])


if __name__ == "__main__":
    unittest.main()

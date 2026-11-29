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


if __name__ == "__main__":
    unittest.main()

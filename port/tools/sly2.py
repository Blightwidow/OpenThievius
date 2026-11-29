# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inspect the Sly 2 decompilation inputs the native port needs.

    python3 port/tools/sly2.py status [--version us|eu] [--source DIR] [--json] [--top N]

Like port/tools/sly1.py, this reads only what sly2-decomp commits: its ByteMatch reports
(progress/<version>/report.json, blockers.json, original_data.json) and, when present, the
index of its unmatched drafts (nonmatching/MANIFEST.tsv). It does not read the executable,
the assembly or the build tree, and it writes nothing.

It answers one question for the port: how much of the game is matched C that a host compiler
can take, and what is left that the port must supply itself.

    matched C             5,735 functions the decompilation rebuilds byte for byte
    unmatched C           functions that still have no matching C: an unverified draft in
                          nonmatching/, or nothing
    permanent blockers    VU0, MMI, COP0, hand-written and remnant functions that stay assembly
                          for good: the port writes a host version of each
    original data         what no C global can define (IOP modules, VU microprograms, kernel code)

"Matched" is the decompilation's own measure (a function is matched when it reproduces retail
exactly); it says nothing about being ready for a host. See docs/PORTING.md in sly2-decomp.
"""

import argparse
import collections
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = ROOT.parent / "sly2-decomp"
SOURCE_ENVIRONMENT = "OPENTHIEVIUS_SOURCE_SLY2"
VERSIONS = ("us", "eu")


def read_json(path):
    if not path.is_file():
        raise SystemExit("error: %s is missing (is this a sly2-decomp checkout?)" % path)
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def draft_count(source):
    """The number of unmatched drafts indexed in nonmatching/MANIFEST.tsv, or None without it."""
    manifest = source / "nonmatching" / "MANIFEST.tsv"
    if not manifest.is_file():
        return None
    with open(manifest, encoding="utf-8") as handle:
        return max(0, sum(1 for line in handle if line.strip()) - 1)


def function_is_matched(function):
    return function.get("fuzzy_match_percent", 0) >= 100


def summarise(version, report, blockers, original_data, drafts, top):
    """The figures of a status report, from the three committed JSON files."""
    functions = [(unit["name"], function) for unit in report["units"] for function in unit.get("functions", [])]
    matched = [function for _, function in functions if function_is_matched(function)]
    partial = [function for _, function in functions
               if not function_is_matched(function) and function.get("fuzzy_match_percent", 0) > 0]
    measures = report["measures"]
    total_code = int(measures["total_code"])
    matched_code = int(measures["matched_code"])

    unit_gaps = []
    for unit in report["units"]:
        unit_measures = unit.get("measures", {})
        gap = int(unit_measures.get("total_code", 0)) - int(unit_measures.get("matched_code", 0))
        if gap > 0:
            unit_gaps.append({"unit": unit["name"], "unmatched_bytes": gap,
                              "unmatched_functions": int(unit_measures.get("total_functions", 0))
                              - int(unit_measures.get("matched_functions", 0))})
    unit_gaps.sort(key=lambda row: -row["unmatched_bytes"])

    categories = []
    for category in report.get("categories", []):
        category_measures = category["measures"]
        categories.append({
            "id": category["id"],
            "name": category["name"],
            "functions": int(category_measures["total_functions"]),
            "matched_functions": int(category_measures["matched_functions"]),
            "code_bytes": int(category_measures["total_code"]),
            "matched_code_percent": round(float(category_measures["matched_code_percent"]), 2),
        })

    return {
        "version": version,
        "functions": int(measures["total_functions"]),
        "matched_functions": int(measures["matched_functions"]),
        "functions_in_units": len(functions),
        "matched_in_units": len(matched),
        "partial_in_units": len(partial),
        "unmatched_functions": int(measures["total_functions"]) - int(measures["matched_functions"]),
        "code_bytes": total_code,
        "matched_code_bytes": matched_code,
        "unmatched_code_bytes": total_code - matched_code,
        "matched_code_percent": round(float(measures["matched_code_percent"]), 2),
        "matched_data_percent": (round(float(measures["matched_data_percent"]), 2)
                                 if "matched_data_percent" in measures else None),
        "drafts": drafts,
        "blockers": {
            "functions": int(blockers["functions"]),
            "bytes": int(blockers["bytes"]),
            "by_kind": blockers.get("kinds", {}),
        },
        "original_data": {
            "bytes": int(original_data["bytes"]),
            "rows": [{"name": row["name"], "kind": row["kind"], "bytes": int(row["bytes"])}
                     for row in original_data.get("rows", [])],
        },
        "categories": categories,
        "largest_gaps": unit_gaps[:top],
        "gap_units": len(unit_gaps),
    }


def print_report(summary):
    print("Sly 2 decompilation (%s)" % summary["version"])
    data = summary["matched_data_percent"]
    print("  matched C           %6d of %d functions; %.2f%% of code, %s of data"
          % (summary["matched_functions"], summary["functions"], summary["matched_code_percent"],
             "not measured" if data is None else "%.2f%%" % data))
    drafts = summary["drafts"]
    print("  unmatched C         %6d functions, %d bytes%s"
          % (summary["unmatched_functions"], summary["unmatched_code_bytes"],
             "" if drafts is None else "; nonmatching/ indexes %d unverified drafts" % drafts))
    blockers = summary["blockers"]
    kinds = ", ".join("%s %d" % item for item in sorted(blockers["by_kind"].items(), key=lambda item: -item[1]))
    print("  permanent blockers  %6d functions, %d bytes (%s): host versions to write"
          % (blockers["functions"], blockers["bytes"], kinds))
    print("  original data       %6d bytes outside C: %s"
          % (summary["original_data"]["bytes"],
             ", ".join("%s %d" % (row["name"], row["bytes"]) for row in summary["original_data"]["rows"][:4])))
    print("\nby category (matched functions / functions, matched code):")
    for category in summary["categories"]:
        print("  %-10s %-26s %5d / %-5d %6.2f%%" % (category["id"], category["name"], category["matched_functions"],
                                                  category["functions"], category["matched_code_percent"]))
    print("\nlargest unmatched code, by unit (%d units have some):" % summary["gap_units"])
    for row in summary["largest_gaps"]:
        print("  %6d bytes %3d functions  %s" % (row["unmatched_bytes"], row["unmatched_functions"], row["unit"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status", help="matched C, unmatched C, blockers and original data")
    status.add_argument("--version", choices=VERSIONS, default="us")
    status.add_argument("--source", help="sly2-decomp checkout (or %s)" % SOURCE_ENVIRONMENT)
    status.add_argument("--json", action="store_true", help="print machine-readable JSON")
    status.add_argument("--top", type=int, default=12, help="units to list (default 12)")
    args = parser.parse_args(argv)

    source = Path(args.source or os.environ.get(SOURCE_ENVIRONMENT) or DEFAULT_SOURCE).expanduser().resolve()
    progress = source / "progress"
    summary = summarise(
        args.version,
        read_json(progress / args.version / "report.json"),
        read_json(progress / "us" / "blockers.json"),
        read_json(progress / "us" / "original_data.json"),
        draft_count(source),
        args.top,
    )
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print_report(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())

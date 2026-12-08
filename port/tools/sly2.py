# SPDX-License-Identifier: AGPL-3.0-or-later
"""Inspect the Sly 2 decompilation inputs the native port needs.

    python3 port/tools/sly2.py status [--version us|eu] [--source DIR] [--json] [--top N]
    python3 port/tools/sly2.py hostable [--source DIR] [--json] [--tsv FILE]
    python3 port/tools/sly2.py services [--source DIR] [--json] [--top N]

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

`hostable` sorts the matched C by what a host build needs from the port, from src/MANIFEST.tsv
(every matched function, with its source file and size), config/us/inline_functions.tsv (the
functions that need a shared inline-assembly helper, include/ps2inline.h or include/vu0inline.h)
and config/us/blockers.tsv:

    plain                 no helper: a host compiler takes the C as it is, once the source is host-portable
    helper-<kind>         uses the shared helpers for VU0 (vu), MMI (mmi) or a system call (system)
                          instructions: the port replaces the helper headers, not each function
    blocker-with-c        in blockers.tsv yet also matched as C (a remnant or a stand-in)

--tsv writes the classified list (address, name, size, file, class). It does not follow calls: a
plain function that calls a blocker still needs that blocker's host version to link.

`services` says how far the port's host services (port/sly2/host/kernel.h and sdk_services.h) cover the `system`
blockers of config/us/blockers.tsv, the EE kernel and SDK calls the game makes through 16-byte syscall stubs
and a few larger glue functions: how many the matched C references (a source file that mentions the name),
how many of those the host implements, and which are still missing, most used first. A name starting with
`func_` is a function the decompilation has not named; its semantics have to be read from retail first.

"Matched" is the decompilation's own measure (a function is matched when it reproduces retail
exactly); it says nothing about being ready for a host. See docs/PORTING.md in sly2-decomp.
"""

import argparse
import collections
import csv
import json
import os
import re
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


MANIFEST = "src/MANIFEST.tsv"
INLINE_FUNCTIONS = "config/us/inline_functions.tsv"
BLOCKERS = "config/us/blockers.tsv"
HELPER_HEADERS = ("include/ps2inline.h", "include/vu0inline.h")
CLASS_PLAIN = "plain"
CLASS_BLOCKER_WITH_C = "blocker-with-c"


def read_tsv(path):
    if not path.is_file():
        raise SystemExit("error: %s is missing (is this a sly2-decomp checkout?)" % path)
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def address_of(row):
    return int(row["address"], 16)


def classify_functions(manifest, inline_functions, blockers):
    """[(row, class)] for every matched function of the manifest."""
    helper_kind = {address_of(row): row["kind"] for row in inline_functions}
    blocked = {address_of(row) for row in blockers}
    classified = []
    for row in manifest:
        address = address_of(row)
        if address in blocked:
            classified.append((row, CLASS_BLOCKER_WITH_C))
        elif address in helper_kind:
            classified.append((row, "helper-" + helper_kind[address]))
        else:
            classified.append((row, CLASS_PLAIN))
    return classified


def count_helper_functions(source):
    """{header: number of static inline helpers} for the shared inline-assembly headers present."""
    counts = {}
    for name in HELPER_HEADERS:
        path = source / name
        if path.is_file():
            counts[name] = sum(1 for line in path.read_text(errors="replace").splitlines()
                               if line.startswith("static inline"))
    return counts


def summarise_hostable(manifest, inline_functions, blockers, helper_functions):
    classified = classify_functions(manifest, inline_functions, blockers)
    functions, size = collections.Counter(), collections.Counter()
    for row, name in classified:
        functions[name] += 1
        size[name] += int(row["size"])
    matched = {address_of(row) for row in manifest}
    blocker_addresses = {address_of(row) for row in blockers}
    unmatched_needing_helpers = [row for row in inline_functions if address_of(row) not in matched
                                 and address_of(row) not in blocker_addresses]
    return {
        "matched_functions": len(manifest),
        "matched_bytes": sum(int(row["size"]) for row in manifest),
        "classes": {name: {"functions": functions[name], "bytes": size[name]} for name in sorted(functions)},
        "unmatched_needing_helpers": len(unmatched_needing_helpers),
        "helper_functions": helper_functions,
        "blockers": len(blockers),
        "blocker_kinds": dict(collections.Counter(row["kind"] for row in blockers)),
    }


def write_classified(path, classified):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["address", "name", "size", "file", "class"])
        for row, name in classified:
            writer.writerow([row["address"], row["name"], row["size"], row["file"], name])


HOST_HEADERS = tuple(Path(__file__).resolve().parents[1] / "sly2" / "host" / name for name in ("kernel.h", "sdk_services.h", "backfills.h", "pad_services.h", "memcard_services.h", "cd_services.h", "sound_services.h", "gs_services.h", "movie_services.h", "world_services.h", "camera_services.h", "window_services.h", "difficulty_services.h", "vtable_services.h", "vu0_services.h", "so_services.h", "geom_services.h", "aseg_services.h", "trap.h"))
SERVICE_DECLARATION = re.compile(r"^(?:[A-Za-z_]\w*[ \t*]+)+\**(\w+)\(", re.MULTILINE)
SERVICE_CONTROLS = "sly2_host_"


def host_service_names(headers=HOST_HEADERS):
    """The EE and SDK calls the host services define, from their headers (the port's own controls left out)."""
    if isinstance(headers, Path):
        headers = (headers,)
    names = set()
    for header in headers:
        names |= set(SERVICE_DECLARATION.findall(header.read_text()))
    return {name for name in names if not name.startswith(SERVICE_CONTROLS)}


def service_coverage(source, blockers, implemented):
    """The `system` blockers with the number of source files that mention each and whether the host has it."""
    texts = []
    for path in sorted((source / "src").rglob("*")):
        if path.suffix in (".c", ".cpp"):
            texts.append(path.read_text(errors="replace"))
    rows = []
    for blocker in blockers:
        if blocker["kind"] != "system":
            continue
        name = blocker["name"]
        pattern = re.compile(r"\b" + re.escape(name) + r"\b")
        rows.append({
            "name": name,
            "address": blocker["address"],
            "size": int(blocker["size"]),
            "files": sum(1 for text in texts if pattern.search(text)),
            "implemented": name in implemented,
            "unnamed": name.startswith("func_"),
        })
    return rows


def summarise_services(rows, top):
    referenced = [row for row in rows if row["files"] > 0]
    missing = sorted((row for row in referenced if not row["implemented"]), key=lambda row: (-row["files"], row["name"]))
    return {
        "system_blockers": len(rows),
        "referenced": len(referenced),
        "implemented": sum(1 for row in rows if row["implemented"]),
        "implemented_and_referenced": sum(1 for row in referenced if row["implemented"]),
        "not_referenced": len(rows) - len(referenced),
        "missing_named": [row for row in missing if not row["unnamed"]][:top],
        "missing_named_total": sum(1 for row in missing if not row["unnamed"]),
        "missing_unnamed": [row for row in missing if row["unnamed"]][:top],
        "missing_unnamed_total": sum(1 for row in missing if row["unnamed"]),
    }


def print_services(summary):
    print("system blockers: %d; %d are mentioned by matched C, %d are not"
          % (summary["system_blockers"], summary["referenced"], summary["not_referenced"]))
    print("host services implement %d of them (%d of the referenced ones)"
          % (summary["implemented"], summary["implemented_and_referenced"]))
    print("\nreferenced and still missing, named (%d):" % summary["missing_named_total"])
    for row in summary["missing_named"]:
        print("  %3d files  %6d bytes  %s" % (row["files"], row["size"], row["name"]))
    print("\nreferenced and still missing, not yet named by the decompilation (%d):" % summary["missing_unnamed_total"])
    for row in summary["missing_unnamed"]:
        print("  %3d files  %6d bytes  %s" % (row["files"], row["size"], row["name"]))


def print_hostable(summary):
    print("matched C: %d functions, %d bytes" % (summary["matched_functions"], summary["matched_bytes"]))
    for name, figures in summary["classes"].items():
        print("  %-16s %6d functions %9d bytes" % (name, figures["functions"], figures["bytes"]))
    helpers = summary["helper_functions"]
    if helpers:
        print("the port replaces %d shared helpers (%s) to cover the helper-* functions"
              % (sum(helpers.values()), ", ".join("%s %d" % (Path(name).name, count) for name, count in helpers.items())))
    print("not matched yet: %d more functions need those helpers" % summary["unmatched_needing_helpers"])
    print("permanent blockers: %d (%s): a host version each"
          % (summary["blockers"], ", ".join("%s %d" % item for item in sorted(summary["blocker_kinds"].items(),
                                                                              key=lambda item: -item[1]))))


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
    hostable = sub.add_parser("hostable", help="matched C by what a host build needs from the port")
    hostable.add_argument("--source", help="sly2-decomp checkout (or %s)" % SOURCE_ENVIRONMENT)
    hostable.add_argument("--json", action="store_true", help="print machine-readable JSON")
    hostable.add_argument("--tsv", type=Path, help="write the classified list of matched functions here")
    services = sub.add_parser("services", help="how far the host kernel services cover the system blockers")
    services.add_argument("--source", help="sly2-decomp checkout (or %s)" % SOURCE_ENVIRONMENT)
    services.add_argument("--json", action="store_true", help="print machine-readable JSON")
    services.add_argument("--top", type=int, default=20, help="rows per list (default 20)")
    args = parser.parse_args(argv)

    source = Path(args.source or os.environ.get(SOURCE_ENVIRONMENT) or DEFAULT_SOURCE).expanduser().resolve()
    if args.command == "services":
        rows = service_coverage(source, read_tsv(source / BLOCKERS), host_service_names())
        summary = summarise_services(rows, args.top)
        if args.json:
            print(json.dumps(summary, indent=2))
        else:
            print_services(summary)
        return 0
    if args.command == "hostable":
        manifest = read_tsv(source / MANIFEST)
        inline_functions = read_tsv(source / INLINE_FUNCTIONS)
        blockers = read_tsv(source / BLOCKERS)
        if args.tsv:
            write_classified(args.tsv, classify_functions(manifest, inline_functions, blockers))
        summary = summarise_hostable(manifest, inline_functions, blockers, count_helper_functions(source))
        if args.json:
            print(json.dumps(summary, indent=2))
        else:
            print_hostable(summary)
        return 0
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

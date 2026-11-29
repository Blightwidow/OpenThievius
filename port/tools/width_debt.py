# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure how far the Sly 1 decompilation is from compiling for 64-bit pointers.

    python3 port/tools/width_debt.py [--source DIR] [--json] [--top N]

The matching build targets 32-bit MIPS, so nothing in sly1-decomp flags code that
only works while pointers are 4 bytes. This tool compiles every unit of the
decompilation's src/ with Clang, syntax only, once for i386 (the control) and once
for x86-64, with the pointer-width warnings on. What appears only on x86-64 is the
debt. It reads the checkout and writes nothing into it; the matched sources are
never edited (docs/port/DESIGN.md).

Two configurations are measured, because sly1-decomp's include/common.h says a port
to 64-bit pointers changes only the two typedefs `sptr` and `uptr`:

    as is        the checkout's include/common.h: retail's 32-bit integers, or as wide
                 as the compiler's pointer once the header chooses by pointer size
    pointer-wide sptr and uptr are as wide as a pointer (forced on a copy)

The report counts, by unique (file, line):

    pointer to smaller int   a pointer cast to a 32-bit integer
    int to pointer           an integer of another size cast to a pointer
    64 to 32 shorten         a 64-bit value silently narrowed
    layout                   a `check_X` size assertion that no longer holds
                             (a field that holds an address, or the vtable pointer)

and, by a plain text search of the sources (rough: expect over- and under-counts):

    raw offset reads         `*(T *)(base + 0x..)`, and those that read a pointer
    uncached aliases         0x20000000, 0x30000000 (uncached) and 0x70000000 (scratchpad)
    inline assembly          `__asm__` outside the PS2 helper headers
    g++ 2.95 extensions      named return values and the `<?` `>?` operators

Not measured: 128-bit values passed by value, callers that pass fewer arguments than the
callee declares, fields that hold a pointer in an `int` with no cast, and what the 311
assembly functions and the VU0 helpers need.

It needs Clang (or $CLANG) and the checkout's tools/modern_check.py, whose copy of the
tree rewrites what a current compiler rejects so the rest of each file is still checked.
"""

import argparse
import collections
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = ROOT.parent / "sly1-decomp"

CONTROL_TARGET = "i386-linux-gnu"
HOST_TARGET = "x86_64-linux-gnu"
WIDTH_WARNINGS = [
    "-Wpointer-to-int-cast",
    "-Wint-to-pointer-cast",
    "-Wshorten-64-to-32",
    "-Wint-conversion",
    "-Wincompatible-pointer-types",
    "-Wpointer-sign",
]
DIAGNOSTIC = re.compile(
    r"^(?P<file>[^:\n]+):(?P<line>\d+):(?P<column>\d+): (?P<severity>error|warning): "
    r"(?P<message>.*?)(?: \[(?P<flag>-W[\w-]+)\])?$",
    re.MULTILINE,
)
LAYOUT_NAME = re.compile(r"'check_(\w+)'")

KIND_POINTER_TO_INT = "pointer to smaller int"
KIND_INT_TO_POINTER = "int to pointer"
KIND_SHORTEN = "64 to 32 shorten"
KIND_LAYOUT = "layout"
KINDS = (KIND_POINTER_TO_INT, KIND_INT_TO_POINTER, KIND_SHORTEN, KIND_LAYOUT)

RAW_OFFSET_READ = re.compile(
    r"\*\s*\(\s*(?P<type>[A-Za-z_][\w \t:]*?)(?P<stars>\s*\*+)\s*\)"
    r"\s*\(\s*(?P<base>(?:[^()\n]|\([^()\n]*\)){1,80}?)\s*\+\s*0x[0-9A-Fa-f]+\s*\)"
)
UNCACHED_ALIAS = re.compile(r"\b0x(?:2|3|7)0000000\b", re.IGNORECASE)
INLINE_ASSEMBLY = re.compile(r"\b__asm__\b|\basm\s*(?:volatile\s*)?\(")
GCC_OPERATOR = re.compile(r"[<>]\?=?")
COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)


def classify(message, flag):
    """The kind of a diagnostic, or None when it is not about pointer width or layout."""
    if "negative size" in message or "static assertion failed" in message:
        return KIND_LAYOUT if LAYOUT_NAME.search(message) else None
    if "cast from pointer to smaller type" in message or flag == "-Wpointer-to-int-cast":
        return KIND_POINTER_TO_INT
    if "cast to pointer from integer of different size" in message or flag == "-Wint-to-pointer-cast":
        return KIND_INT_TO_POINTER
    if flag == "-Wshorten-64-to-32" or "implicit conversion loses integer precision" in message:
        return KIND_SHORTEN
    return None


def parse_diagnostics(stderr):
    """[(file, line, kind, message)] of the width and layout diagnostics in Clang's output."""
    found = []
    for match in DIAGNOSTIC.finditer(stderr):
        kind = classify(match.group("message"), match.group("flag"))
        if kind:
            found.append((match.group("file"), int(match.group("line")), kind, match.group("message")))
    return found


def without_comments(text):
    """The text with comments blanked, keeping every newline so line numbers stay."""
    return COMMENT.sub(lambda match: re.sub(r"[^\n]", " ", match.group(0)), text)


def raw_offset_reads(text):
    """(all reads, reads of a pointer) of `*(T *)(base + 0x..)` in the text."""
    reads = pointers = 0
    for match in RAW_OFFSET_READ.finditer(without_comments(text)):
        reads += 1
        if len(match.group("stars").strip()) > 1 or match.group("type").rstrip().endswith("*"):
            pointers += 1
    return reads, pointers


def count_lines(pattern, text):
    return sum(1 for line in without_comments(text).splitlines() if pattern.search(line))


def clang_executable():
    clang = os.environ.get("CLANG") or shutil.which("clang")
    if not clang:
        raise SystemExit("error: needs Clang on PATH or in $CLANG")
    return clang


def load_modern_check(source):
    """The checkout's tools/modern_check.py, which knows its units and how to mirror them."""
    tools = source / "tools"
    if not (tools / "modern_check.py").is_file():
        raise SystemExit("error: %s has no tools/modern_check.py (is it a sly1-decomp checkout?)" % source)
    sys.path.insert(0, str(tools))
    import modern_check  # noqa: E402

    return modern_check


def compile_unit(modern_check, clang, mirror, unit, target):
    language = ["-x", "c", "-std=gnu89"] if unit.endswith(".c") else ["-x", "c++", "-std=gnu++98"]
    flags = [flag for flag in modern_check.FLAGS if flag not in ("-w", "--target=mipsel-linux-gnu")]
    result = subprocess.run(
        [clang, "--target=" + target] + flags + WIDTH_WARNINGS + language + [unit],
        capture_output=True, text=True, cwd=mirror,
    )
    sites = {}
    for path, line, kind, message in parse_diagnostics(result.stderr):
        if os.path.isabs(path):
            path = os.path.relpath(os.path.realpath(path), os.path.realpath(mirror))
        if path in modern_check.HELPERS:
            continue
        if kind != KIND_LAYOUT and (modern_check.PS2.search(message) or modern_check.TOOLCHAIN.search(message)):
            continue
        layout = LAYOUT_NAME.search(message)
        sites[(path, line, kind)] = layout.group(1) if layout else ""
    return sites


def compile_all(modern_check, clang, mirror, target):
    """{(file, line, kind): layout type name or ''} for every unit, each site once."""
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        per_unit = list(pool.map(lambda unit: compile_unit(modern_check, clang, mirror, unit, target),
                                 modern_check.units()))
    merged = {}
    for sites in per_unit:
        merged.update(sites)
    return merged


# include/common.h as it was before it chose by pointer size, and as it is since.
ADDRESS_INTEGERS = re.compile(
    r"#if defined\(__SIZEOF_POINTER__\)[^\n]*\n.*?typedef s32 sptr;\ntypedef u32 uptr;\n#endif\n"
    r"|typedef s32 sptr;\ntypedef u32 uptr;\n",
    re.DOTALL,
)


def widen_address_integers(mirror):
    """Make sptr and uptr as wide as a pointer in the mirrored copy, whatever the header says."""
    header = Path(mirror) / "include" / "common.h"
    widened, count = ADDRESS_INTEGERS.subn("typedef long sptr;\ntypedef unsigned long uptr;\n", header.read_text())
    if count != 1:
        raise SystemExit("error: include/common.h does not define sptr and uptr in a form this tool knows")
    header.write_text(widened)


def width_debt(source):
    """Measure the checkout: {configuration: {site: layout name}} for the two configurations."""
    modern_check = load_modern_check(source)
    clang = clang_executable()
    with tempfile.TemporaryDirectory(prefix="sly1-width-") as mirror:
        modern_check.mirror(mirror)
        control = compile_all(modern_check, clang, mirror, CONTROL_TARGET)
        as_is = compile_all(modern_check, clang, mirror, HOST_TARGET)
        widen_address_integers(mirror)
        pointer_wide = compile_all(modern_check, clang, mirror, HOST_TARGET)
    return {
        "as is": {site: name for site, name in as_is.items() if site not in control},
        "pointer-wide": {site: name for site, name in pointer_wide.items() if site not in control},
    }, len(modern_check.units()), len(control)


def text_survey(source, modern_check):
    """Counts from a plain text search of src/ and include/ (rough)."""
    helper_headers = {Path(name).name for name in modern_check.HELPERS}
    totals = collections.Counter()
    files = collections.defaultdict(collections.Counter)
    for directory in ("src", "include"):
        for path in sorted((source / directory).rglob("*")):
            if path.suffix not in (".c", ".cpp", ".h", ".inc"):
                continue
            text = path.read_text(errors="replace")
            relative = str(path.relative_to(source))
            reads, pointers = raw_offset_reads(text)
            counts = {
                "raw offset reads": reads,
                "raw offset pointer reads": pointers,
                "uncached aliases": count_lines(UNCACHED_ALIAS, text),
                "inline assembly": 0 if path.name in helper_headers else count_lines(INLINE_ASSEMBLY, text),
                "g++ extensions": count_lines(GCC_OPERATOR, text) + len(modern_check.standard_returns(text)[1]),
            }
            for name, value in counts.items():
                if value:
                    totals[name] += value
                    files[name][relative] += value
    return totals, files


def directory_of(path):
    """src/main, src/lib and so on; include/ is one directory."""
    parts = path.split("/")
    return "/".join(parts[:2]) if parts[0] == "src" else parts[0]


def summarise(debt, text_totals, text_files, unit_count, control_count):
    configurations = {}
    for name, sites in debt.items():
        by_kind = collections.Counter(kind for (_, _, kind) in sites)
        by_file = collections.Counter(path for (path, _, _) in sites)
        by_directory = collections.Counter(directory_of(path) for (path, _, _) in sites)
        layout_types = sorted({layout for layout in sites.values() if layout})
        configurations[name] = {
            "sites": len(sites),
            "files": len(by_file),
            "by_kind": {kind: by_kind[kind] for kind in KINDS},
            "by_directory": dict(by_directory.most_common()),
            "top_files": by_file.most_common(25),
            "layout_types": layout_types,
        }
    return {
        "units": unit_count,
        "control_sites": control_count,
        "configurations": configurations,
        "text_search": dict(text_totals),
        "text_search_top_files": {name: counts.most_common(10) for name, counts in text_files.items()},
    }


def print_report(report, top):
    print("units compiled: %d; sites that also fail on the i386 control (ignored): %d"
          % (report["units"], report["control_sites"]))
    for name, data in report["configurations"].items():
        print("\nsptr and uptr %s: %d sites in %d files" % (name, data["sites"], data["files"]))
        for kind, count in data["by_kind"].items():
            print("  %-24s %d" % (kind, count))
        print("  by directory: %s" % ", ".join("%s %d" % item for item in data["by_directory"].items()))
    pointer_wide = report["configurations"]["pointer-wide"]
    print("\nfiles with most pointer-wide sites:")
    for path, count in pointer_wide["top_files"][:top]:
        print("  %4d %s" % (count, path))
    print("\ntext search (rough):")
    for name, count in sorted(report["text_search"].items()):
        print("  %-26s %d" % (name, count))
    print("\nlayout checks failing: %d of the `check_X` assertions (names in --json)"
          % len(pointer_wide["layout_types"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", help="sly1-decomp checkout (or OPENTHIEVIUS_SOURCE_SLY1)")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--top", type=int, default=15, help="files to list (default 15)")
    args = parser.parse_args(argv)
    source = Path(args.source or os.environ.get("OPENTHIEVIUS_SOURCE_SLY1") or DEFAULT_SOURCE).expanduser().resolve()
    if not source.is_dir():
        raise SystemExit("error: %s is not a directory" % source)
    debt, unit_count, control_count = width_debt(source)
    text_totals, text_files = text_survey(source, load_modern_check(source))
    report = summarise(debt, text_totals, text_files, unit_count, control_count)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report, args.top)
    return 0


if __name__ == "__main__":
    sys.exit(main())

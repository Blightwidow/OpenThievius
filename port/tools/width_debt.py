# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure how far the Sly 1 decompilation is from compiling for 64-bit pointers.

    python3 port/tools/width_debt.py [--game sly1|sly2] [--source DIR] [--json] [--top N]

The matching build targets 32-bit MIPS, so nothing in a decompilation flags code that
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
    layout                   a `check_X` size assertion that no longer holds; each failing
                             type is probed for its real size and sorted by cause: polymorphic,
                             pointer width only (right size on i386), or other

and, by a plain text search of the sources (rough: expect over- and under-counts):

    raw offset reads         `*(T *)(base + 0x..)`, and those that read a pointer
    uncached aliases         0x20000000, 0x30000000 (uncached) and 0x70000000 (scratchpad)
    inline assembly          `__asm__` outside the PS2 helper headers
    g++ 2.95 extensions      named return values and the `<?` `>?` operators

Not measured: 128-bit values passed by value, callers that pass fewer arguments than the
callee declares, fields that hold a pointer in an `int` with no cast, and what the 311
assembly functions and the VU0 helpers need.

It needs Clang (or $CLANG). For Sly 1 it uses the checkout's tools/modern_check.py, whose copy
of the tree rewrites what a current compiler rejects so the rest of each file is still checked;
sly2-decomp has no such tool, so a plain copy of include/ and src/ is compiled (and
include/types.h holds its sptr and uptr).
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
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GAMES = {
    "sly1": {"directory": "sly1-decomp", "environment": "OPENTHIEVIUS_SOURCE_SLY1"},
    "sly2": {"directory": "sly2-decomp", "environment": "OPENTHIEVIUS_SOURCE_SLY2"},
}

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
LAYOUT_CHECK = re.compile(
    r"typedef char check_\w+\[\(?sizeof\((?P<type>[^)]+)\)\s*==\s*(?P<expected>0x[0-9A-Fa-f]+|\d+)\)?\s*\?\s*1\s*:\s*-1\];"
)
PROBE_RESULT = re.compile(
    r"^[^:\n]+:(?P<line>\d+):\d+: error: implicit instantiation of undefined template "
    r"'(?P<probe>Size|Poly)<(?P<value>\w+)>'",
    re.MULTILINE,
)
PROBE_FIRST_LINE = 3  # the include and the template declarations come first; two probes per type

CAUSE_POLYMORPHIC = "polymorphic (the vtable pointer moves)"
CAUSE_POINTER_WIDTH = "pointer width only (right size on i386)"
CAUSE_OTHER = "other (wrong on i386 too)"
# A line that asserts retail's layout (sly2-decomp's SLY2_SIZE_CHECK and SLY2_OFFSET_CHECK, which find a
# field's offset by casting a pointer to an integer): it is a layout check whatever Clang says of it.
LAYOUT_ASSERTION = re.compile(r"\b\w*(?:SIZE|OFFSET)_CHECK\s*\(|\bcheck_\w+\s*\[")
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


def sly2_profile(source):
    """What tools/modern_check.py gives for Sly 1, for a sly2-decomp checkout (which has no such tool):
    its units, the Clang flags that read them, and a copy of the tree."""
    def units():
        return sorted(str(path.relative_to(source)) for path in (source / "src").rglob("*")
                      if path.suffix in (".c", ".cpp"))

    def mirror(directory):
        for name in ("include", "src"):
            shutil.copytree(source / name, Path(directory) / name)
        return []

    return types.SimpleNamespace(
        units=units,
        mirror=mirror,
        standard_returns=lambda text: (text, []),
        FLAGS=["-fsyntax-only", "-ferror-limit=0", "-fno-color-diagnostics", "-fno-spell-checking",
               "-Wno-everything", "-Iinclude", "-Isrc", "-D__GNUC__=2", "-D__GNUC_MINOR__=95",
               "-D__mips__", "-D__R5900__"],
        # The shared inline-assembly helpers a port replaces (include/ps2inline.h, include/vu0inline.h).
        HELPERS={"include/ps2inline.h", "include/vu0inline.h"},
        PS2=re.compile(r"in asm$|unknown register name|impossible constraint|invalid output constraint"),
        TOOLCHAIN=re.compile(r"'__builtin_(?:next_arg|args_info|saveregs)'"),
        address_header="include/types.h",
    )


def load_project(source):
    """How to read a checkout: Sly 1's own tools/modern_check.py, or the profile for Sly 2."""
    modern_check = source / "tools" / "modern_check.py"
    if modern_check.is_file():
        sys.path.insert(0, str(source / "tools"))
        import modern_check as module  # noqa: E402

        module.address_header = "include/common.h"
        return module
    if (source / "include" / "types.h").is_file() and (source / "src").is_dir():
        return sly2_profile(source)
    raise SystemExit("error: %s is neither a sly1-decomp nor a sly2-decomp checkout" % source)


def is_layout_assertion(path, line):
    """Whether this line of the file is one of the layout assertions."""
    try:
        return bool(LAYOUT_ASSERTION.search(path.read_text(errors="replace").split("\n")[line - 1]))
    except (OSError, IndexError):
        return False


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
        if kind != KIND_LAYOUT and is_layout_assertion(Path(mirror) / path, line):
            kind = KIND_LAYOUT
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


def layout_checks(mirror):
    """[(header, [(type, expected size)])] for every header of the mirror that asserts sizes."""
    found = []
    for header in sorted((Path(mirror) / "include").glob("*.h")):
        checks = [(match.group("type").strip(), int(match.group("expected"), 0))
                  for match in LAYOUT_CHECK.finditer(header.read_text())]
        if checks:
            found.append(("include/" + header.name, checks))
    return found


def probe_is_reliable(stderr):
    """False when the header did not compile on its own (it relies on its includer), which
    makes the sizes Clang then reports meaningless. Size assertions failing is expected."""
    for match in DIAGNOSTIC.finditer(stderr):
        if match.group("severity") != "error":
            continue
        message = match.group("message")
        if "implicit instantiation of undefined template" in message or classify(message, None) == KIND_LAYOUT:
            continue
        return False
    return True


def probe_layouts(modern_check, clang, mirror, header, checks, target):
    """({index: sizeof}, {index: is polymorphic}, reliable) of the checked types, from Clang's errors."""
    lines = ['#include "%s"' % header, "template<unsigned long> struct Size; template<bool> struct Poly;"]
    for index, (type_name, _) in enumerate(checks):
        lines.append("Size<sizeof(%s)> size_%d;" % (type_name, index))
        lines.append("Poly<__is_polymorphic(%s)> poly_%d;" % (type_name, index))
    probe = Path(mirror) / ("_probe_%s_%s.cpp" % (header.replace("/", "_").replace(".h", ""), target.split("-")[0]))
    probe.write_text("\n".join(lines) + "\n")
    flags = [flag for flag in modern_check.FLAGS if flag not in ("-w", "--target=mipsel-linux-gnu")]
    result = subprocess.run([clang, "--target=" + target] + flags + ["-x", "c++", "-std=gnu++98", probe.name],
                            capture_output=True, text=True, cwd=mirror)
    sizes, polymorphic = {}, {}
    for match in PROBE_RESULT.finditer(result.stderr):
        index = (int(match.group("line")) - PROBE_FIRST_LINE) // 2
        if match.group("probe") == "Size":
            sizes[index] = int(match.group("value"))
        else:
            polymorphic[index] = match.group("value") == "true"
    return sizes, polymorphic, probe_is_reliable(result.stderr)


def layout_cause(expected, control_size, host_size, polymorphic):
    """Why a size check fails on the host: a cause, or None when the size is right."""
    if host_size == expected:
        return None
    if polymorphic:
        return CAUSE_POLYMORPHIC
    return CAUSE_POINTER_WIDTH if control_size == expected else CAUSE_OTHER


def layout_causes(modern_check, clang, mirror):
    """{cause: [{type, expected, control, host}]} for the failing size checks, by what the mirror says."""
    def probe_both(item):
        header, checks = item
        return (checks, probe_layouts(modern_check, clang, mirror, header, checks, CONTROL_TARGET),
                probe_layouts(modern_check, clang, mirror, header, checks, HOST_TARGET))

    causes = collections.defaultdict(list)
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        for checks, control, host in pool.map(probe_both, layout_checks(mirror)):
            (control_sizes, _, control_reliable), (host_sizes, polymorphic, host_reliable) = control, host
            for index, (type_name, expected) in enumerate(checks):
                if not (control_reliable and host_reliable) or index not in control_sizes or index not in host_sizes:
                    causes["not probed"].append({"type": type_name, "expected": expected})
                    continue
                cause = layout_cause(expected, control_sizes[index], host_sizes[index], polymorphic.get(index, False))
                if cause:
                    causes[cause].append({"type": type_name, "expected": expected,
                                          "control": control_sizes[index], "host": host_sizes[index]})
    return {cause: sorted(rows, key=lambda row: row["type"]) for cause, rows in causes.items()}


def staged_flags(source, port, staged_root, abi_header):
    """Clang flags for a staged unit, as port/tools/compile_decomp_host32.py compiles it."""
    flags = ["-fsyntax-only", "-ferror-limit=0", "-fno-color-diagnostics", "-fno-spell-checking",
             "-std=gnu++20", "-fno-exceptions", "-fno-rtti", "-flax-vector-conversions",
             "-Wno-everything", "-include", str(abi_header)]
    names_header = source / "include" / "names.h"
    if names_header.is_file():
        flags += ["-include", str(names_header)]
    return flags + ["-I", str(port / "sly1" / "host32" / "include"), "-I", str(staged_root / "include"),
                    "-I", str(source / "include")]


def compile_staged_unit(clang, staged_unit, staged_root, source, port, target, abi_header):
    """{(file, line, kind): ''} for one staged unit, with files named relative to the staged tree."""
    relative = staged_unit.relative_to(staged_root)
    command = ([clang, "--target=" + target] + staged_flags(source, port, staged_root, abi_header)
               + WIDTH_WARNINGS
               + ["-I", str(source / "src" / relative.parent), "-x", "c++", str(staged_unit)])
    result = subprocess.run(command, capture_output=True, text=True)
    sites = {}
    for path, line, kind, _ in parse_diagnostics(result.stderr):
        absolute = Path(path)
        for base in (staged_root, source):
            try:
                path = str(absolute.relative_to(base))
                break
            except ValueError:
                continue
        sites[(path, line, kind)] = ""
    return sites


def staged_width_debt(staged_root, source, port):
    """The sites that fail only on x86-64 in the staged sources: [(file, line, kind)] and the unit count.

    Each unit is compiled twice, syntax only: for i386 with host_abi.h (the control) and for
    x86-64 with host_abi64.h. The staged sources are what the port compiles, so this is what its
    own rewrites have not yet fixed."""
    clang = clang_executable()
    units = sorted(path for path in staged_root.rglob("*") if path.suffix in (".c", ".cpp")
                   and path.relative_to(staged_root).parts[0] != "include")

    def both(unit):
        control = compile_staged_unit(clang, unit, staged_root, source, port, CONTROL_TARGET, port / "sly1" / "host_abi.h")
        host = compile_staged_unit(clang, unit, staged_root, source, port, HOST_TARGET, port / "sly1" / "host_abi64.h")
        return control, host

    control, host = {}, {}
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        for unit_control, unit_host in pool.map(both, units):
            control.update(unit_control)
            host.update(unit_host)
    return sorted(site for site in host if site not in control), len(units)


def widen_address_integers(mirror, address_header="include/common.h"):
    """Make sptr and uptr as wide as a pointer in the mirrored copy, whatever the header says."""
    header = Path(mirror) / address_header
    widened, count = ADDRESS_INTEGERS.subn("typedef long sptr;\ntypedef unsigned long uptr;\n", header.read_text())
    if count != 1:
        raise SystemExit("error: %s does not define sptr and uptr in a form this tool knows" % address_header)
    header.write_text(widened)


def width_debt(source):
    """Measure the checkout: the sites of each configuration, the unit count and why layouts fail."""
    modern_check = load_project(source)
    clang = clang_executable()
    with tempfile.TemporaryDirectory(prefix="width-debt-") as mirror:
        modern_check.mirror(mirror)
        control = compile_all(modern_check, clang, mirror, CONTROL_TARGET)
        as_is = compile_all(modern_check, clang, mirror, HOST_TARGET)
        widen_address_integers(mirror, modern_check.address_header)
        pointer_wide = compile_all(modern_check, clang, mirror, HOST_TARGET)
        causes = layout_causes(modern_check, clang, mirror)
    return {
        "debt": {
            "as is": {site: name for site, name in as_is.items() if site not in control},
            "pointer-wide": {site: name for site, name in pointer_wide.items() if site not in control},
        },
        "units": len(modern_check.units()),
        "control_sites": len(control),
        "layout_causes": causes,
    }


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


def summarise(measurement, text_totals, text_files):
    debt = measurement["debt"]
    configurations = {}
    for name, sites in debt.items():
        by_kind = collections.Counter(kind for (_, _, kind) in sites)
        by_file = collections.Counter(path for (path, _, kind) in sites if kind != KIND_LAYOUT)
        by_directory = collections.Counter(directory_of(path) for (path, _, _) in sites)
        layout_types = sorted({layout for layout in sites.values() if layout})
        configurations[name] = {
            "sites": len(sites),
            "code_sites": len(sites) - by_kind[KIND_LAYOUT],
            "files": len(by_file),
            "by_kind": {kind: by_kind[kind] for kind in KINDS},
            "by_directory": dict(by_directory.most_common()),
            "top_files": by_file.most_common(25),
            "layout_types": layout_types,
        }
    return {
        "units": measurement["units"],
        "control_sites": measurement["control_sites"],
        "layout_causes": measurement["layout_causes"],
        "configurations": configurations,
        "text_search": dict(text_totals),
        "text_search_top_files": {name: counts.most_common(10) for name, counts in text_files.items()},
    }


def print_report(report, top):
    print("units compiled: %d; sites that also fail on the i386 control (ignored): %d"
          % (report["units"], report["control_sites"]))
    for name, data in report["configurations"].items():
        print("\nsptr and uptr %s: %d sites, %d of them code (the rest are layout assertions), in %d files"
              % (name, data["sites"], data["code_sites"], data["files"]))
        for kind, count in data["by_kind"].items():
            print("  %-24s %d" % (kind, count))
        print("  by directory: %s" % ", ".join("%s %d" % item for item in data["by_directory"].items()))
    pointer_wide = report["configurations"]["pointer-wide"]
    print("\nfiles with most pointer-wide code sites (layout assertions left out):")
    for path, count in pointer_wide["top_files"][:top]:
        print("  %4d %s" % (count, path))
    print("\ntext search (rough):")
    for name, count in sorted(report["text_search"].items()):
        print("  %-26s %d" % (name, count))
    print("\nwhy the size checks fail on x86-64 (pointer-wide; types listed by --json):")
    for cause, rows in report["layout_causes"].items():
        print("  %-42s %d" % (cause, len(rows)))
    for row in report["layout_causes"].get(CAUSE_OTHER, []):
        print("    %s: expected %#x, i386 %#x, x86-64 %#x" % (row["type"], row["expected"], row["control"], row["host"]))


def print_staged_report(sites, unit_count, top):
    by_kind = collections.Counter(kind for (_, _, kind) in sites)
    by_file = collections.Counter(path for (path, _, _) in sites)
    print("staged units compiled: %d; sites that fail only on x86-64: %d in %d files"
          % (unit_count, len(sites), len(by_file)))
    for kind in KINDS:
        print("  %-24s %d" % (kind, by_kind[kind]))
    print("files with most sites:")
    for path, count in by_file.most_common(top):
        print("  %4d %s" % (count, path))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--game", choices=sorted(GAMES), default="sly1",
                        help="which decompilation (default sly1; the default checkout is beside this one)")
    parser.add_argument("--source", help="the checkout (or OPENTHIEVIUS_SOURCE_SLY1 / OPENTHIEVIUS_SOURCE_SLY2)")
    parser.add_argument("--staged", type=Path, metavar="DIR",
                        help="measure the staged sources instead (the <out>/staged directory that "
                             "compile_decomp_host32.py --stage-only wrote)")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--top", type=int, default=15, help="files to list (default 15)")
    args = parser.parse_args(argv)
    game = GAMES[args.game]
    source = Path(args.source or os.environ.get(game["environment"]) or ROOT.parent / game["directory"])
    source = source.expanduser().resolve()
    if not source.is_dir():
        raise SystemExit("error: %s is not a directory" % source)
    if args.staged:
        sites, unit_count = staged_width_debt(args.staged.expanduser().resolve(), source, ROOT / "port")
        if args.json:
            print(json.dumps({"units": unit_count, "sites": sites}, indent=2))
        else:
            print_staged_report(sites, unit_count, args.top)
        return 0
    measurement = width_debt(source)
    text_totals, text_files = text_survey(source, load_project(source))
    report = summarise(measurement, text_totals, text_files)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report, args.top)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: AGPL-3.0-or-later
"""List where sly2-decomp's source holds a retail address as a number where a host needs a pointer.

    python3 port/tools/address_tables.py [--source DIR] [--tsv FILE] [--unresolved]

The matched C and the data files carry the executable's own addresses in two forms a 64-bit host cannot follow: a table of integers
whose entries are addresses of functions and data (`unsigned int D_002BE320[2] = {0x29a7a8, 0x2a28e8};`, read by InitFonts as
records), and a pointer cast of a constant (`(void *)0x1a7630`). Each is a place where a typed pointer to a defined object would
let the code run on a host. This reads src/ and reports each one, with what the address is:

    function    the start of a function of src/MANIFEST.tsv (the entry exists; a pointer to it needs its name)
    data        the address of a data symbol the source names (D_, B_, RO_, g_ and a 6-digit address): a pointer to that symbol
    undefined   an address in the executable's data range that no symbol the source mentions starts at: the data is not defined yet
                (or it is inside a larger object), which is what stops a host run
    round       a multiple of 4 KiB that no symbol starts at: usually a size or a limit, listed apart so it does not bury the others

Only integer and pointer tables are read (not float or byte ones), and only values in the executable's range 0x100000-0x4F0000
that are aligned to 4 count. An integer that is a hash or a size in that range is a false positive: the report says which table
and which entry, so a person decides. Standard library only; reads the checkout, never writes to it.
"""

import argparse
import collections
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sly2  # noqa: E402

LOW, HIGH = 0x100000, 0x4F0000
HEX = r"0[xX][0-9a-fA-F]{5,6}(?![0-9a-fA-F])"
CAST = re.compile(r"\(\s*(?:const\s+)?(?:volatile\s+)?[A-Za-z_][\w ]*\s*\*\s*\)\s*(" + HEX + r")")
TABLE = re.compile(r"^(?P<type>(?:const\s+)?(?:unsigned\s+int|unsigned|signed\s+int|int|u32|s32|uptr|sptr|void\s*\*|char\s*\*|[A-Za-z_]\w*\s*\*))"
                   r"\s+(?P<name>[A-Za-z_]\w*)\s*\[[^\]]*\]\s*=\s*\{(?P<body>.*?)\}\s*;", re.MULTILINE | re.DOTALL)
SYMBOL = re.compile(r"\b(?:D|B|RO|SD|g|STR|D_STR|RO_STR)_([0-9A-Fa-f]{6,8})\b")
COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)


class Hit:
    def __init__(self, file, line, kind, owner, value, target, detail):
        self.file, self.line, self.kind, self.owner = file, line, kind, owner
        self.value, self.target, self.detail = value, target, detail


def strip_comments(text):
    """The text with comments blanked out, newlines kept, so line numbers stay."""
    return COMMENT.sub(lambda match: re.sub(r"[^\n]", " ", match.group()), text)


def symbol_addresses(files):
    """{address: [names]} of the data symbols the source mentions by name (the name ends with its retail address)."""
    found = collections.defaultdict(set)
    for text in files.values():
        for match in SYMBOL.finditer(text):
            found[int(match.group(1), 16)].add(match.group(0))
    return found


def classify(value, functions, symbols):
    if value in functions:
        return "function", functions[value]
    if value in symbols:
        return "data", sorted(symbols[value])[0]
    if value % 0x1000 == 0:
        return "round", ""  # a multiple of 4 KiB: more often a size or a limit (0x1FE000, 0x240000) than where an object starts
    return "undefined", ""


def line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def scan(source):
    """[Hit] for every address-valued table entry and pointer cast of a constant under source/src."""
    manifest = sly2.read_tsv(Path(source) / sly2.MANIFEST)
    functions = {int(row["address"], 16): row["name"] for row in manifest}
    calls = Path(source) / "config" / "us" / "calls.tsv"  # every function of the executable, the assembly ones too
    if calls.is_file():
        for line in calls.read_text().splitlines()[1:]:
            fields = line.split("\t")
            if len(fields) >= 2 and fields[0].upper().startswith("0X"):
                functions.setdefault(int(fields[0], 16), fields[1])
    files = {}
    for path in sorted((Path(source) / "src").rglob("*")):
        if path.suffix in (".c", ".cpp") and path.name != "MANIFEST.tsv":
            files[path.relative_to(Path(source) / "src").as_posix()] = strip_comments(path.read_text(errors="replace"))
    symbols = symbol_addresses(files)
    hits = []
    for file, text in files.items():
        for match in TABLE.finditer(text):
            if "float" in match.group("type") or match.group("type").startswith("char") and "*" not in match.group("type"):
                continue
            body_start = match.start("body")
            for entry in re.finditer(HEX, match.group("body")):
                value = int(entry.group(), 16)
                if LOW <= value < HIGH and value % 4 == 0:
                    kind, target = classify(value, functions, symbols)
                    hits.append(Hit(file, line_of(text, body_start + entry.start()), "table", match.group("name"), value, kind, target))
        for match in CAST.finditer(text):
            value = int(match.group(1), 16)
            if LOW <= value < HIGH and value % 4 == 0:
                kind, target = classify(value, functions, symbols)
                hits.append(Hit(file, line_of(text, match.start(1)), "cast", "", value, kind, target))
    return hits


def summarise(hits):
    """Counts: by form and what the address is, and the files with the most undefined ones."""
    counts = collections.Counter((hit.kind, hit.target) for hit in hits)
    undefined_by_file = collections.Counter(hit.file for hit in hits if hit.target == "undefined")
    return counts, undefined_by_file


def print_report(hits, unresolved_only):
    shown = [hit for hit in hits if hit.target == "undefined"] if unresolved_only else hits
    counts, undefined_by_file = summarise(hits)
    print("%d addresses held as numbers (%d tables entries, %d pointer casts of constants)" % (
        len(hits), sum(1 for hit in hits if hit.kind == "table"), sum(1 for hit in hits if hit.kind == "cast")))
    for (kind, target), count in sorted(counts.items()):
        print("  %-5s -> %-9s %5d" % (kind, target, count))
    print("files with the most undefined targets:")
    for file, count in undefined_by_file.most_common(15):
        print("  %4d  %s" % (count, file))
    print()
    for hit in shown:
        print("%s:%d\t%s\t%s\t0x%06X\t%s\t%s" % (hit.file, hit.line, hit.kind, hit.owner, hit.value, hit.target, hit.detail))


def write_tsv(path, hits):
    lines = ["file\tline\tkind\ttable\taddress\ttarget\tname"]
    lines += ["%s\t%d\t%s\t%s\t0x%06X\t%s\t%s" % (hit.file, hit.line, hit.kind, hit.owner, hit.value, hit.target, hit.detail) for hit in hits]
    Path(path).write_text("\n".join(lines) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", help="sly2-decomp checkout (or %s)" % sly2.SOURCE_ENVIRONMENT)
    parser.add_argument("--tsv", type=Path, help="write every hit to this file")
    parser.add_argument("--unresolved", action="store_true", help="print only the addresses no symbol starts at")
    args = parser.parse_args(argv)
    source = Path(args.source or os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser().resolve()
    if not (source / sly2.MANIFEST).is_file():
        raise SystemExit("error: no sly2-decomp checkout at %s (pass --source or set %s)" % (source, sly2.SOURCE_ENVIRONMENT))
    hits = scan(source)
    if args.tsv:
        write_tsv(args.tsv, hits)
    print_report(hits, args.unresolved)


if __name__ == "__main__":
    main()

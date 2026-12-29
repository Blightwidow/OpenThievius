#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Typed edits kept as one readable file per staged unit, in port/sly2/edits.

A file holds blocks of exact text of the decompilation and what the host build puts there instead:

    <<<<<<< old
    ...
    =======
    ...
    >>>>>>> new

The path of the file is the unit's with "@" for "/" and ".edit" appended. Each old text must occur exactly once when its
block is applied; lines outside the blocks are ignored. An edit file replaces whatever stage_sly2 defines for its unit.

    python3 port/tools/sly2_edit_blocks.py UNIT ORIGINAL RESOLVED    # write the edit file that turns ORIGINAL into RESOLVED
"""
import difflib
import re
import sys
from pathlib import Path

DIRECTORY = Path(__file__).resolve().parent.parent / "sly2" / "edits"
BLOCK = re.compile(r"^<<<<<<< old\n(.*?)^=======\n(.*?)^>>>>>>> new\n", re.MULTILINE | re.DOTALL)
HEADER = "SPDX-License-Identifier: GPL-3.0-or-later\nHost edits of %s (sly2-decomp, GPL-3.0-or-later).\n\n"


def edit_path(unit, directory=DIRECTORY):
    return Path(directory) / (unit.replace("/", "@") + ".edit")


def parse(text):
    """The typed edits (pattern, replacement, count) of an edit file's text."""
    return [(re.escape(old), new.replace("\\", "\\\\"), 1) for old, new in BLOCK.findall(text)]


def load(directory=DIRECTORY):
    """{unit: typed edits} of every edit file."""
    return {path.name[:-len(".edit")].replace("@", "/"): parse(path.read_text()) for path in sorted(Path(directory).glob("*.edit"))}


def blocks(original, resolved):
    """(old, new) blocks of whole lines that turn `original` into `resolved`, each old text unique when its turn comes."""
    old_lines, new_lines = original.splitlines(True), resolved.splitlines(True)
    changes = [code for code in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes()
               if code[0] != "equal"]
    spans = [(first, last, start, end) for _, first, last, start, end in changes]
    index = 0
    while index < len(spans):
        first, last, start, end = spans[index]
        while True:
            old = "".join(old_lines[first:last])
            if old and original.count(old) == 1:
                break
            if first > 0:
                first, start = first - 1, start - 1
            if last < len(old_lines):
                last, end = last + 1, end + 1
            # swallow the neighbouring changes the context now reaches
            while index and spans[index - 1][1] >= first:
                previous = spans.pop(index - 1)
                index -= 1
                first, start = min(first, previous[0]), min(start, previous[2])
            while index + 1 < len(spans) and spans[index + 1][0] <= last:
                following = spans.pop(index + 1)
                last, end = max(last, following[1]), max(end, following[3])
        spans[index] = (first, last, start, end)
        index += 1
    return [("".join(old_lines[first:last]), "".join(new_lines[start:end])) for first, last, start, end in spans]


def write(unit, original, resolved, directory=DIRECTORY):
    """Writes the unit's edit file and checks that it gives `resolved` back. When nothing differs the file has no blocks:
    it still drops what stage_sly2 defines for the unit."""
    for name, text in (("original", original), ("resolved", resolved)):
        if text and not text.endswith("\n"):
            raise ValueError("%s: the %s text does not end with a newline" % (unit, name))
    path = edit_path(unit, directory)
    body = "".join("<<<<<<< old\n%s=======\n%s>>>>>>> new\n" % block for block in blocks(original, resolved))
    text = original
    for pattern, replacement, _ in parse(body):
        assert len(re.findall(pattern, text)) == 1, "%s: a block is not unique" % unit
        text = re.sub(pattern, replacement, text)
    assert text == resolved, "%s: the blocks do not give the resolved text back" % unit
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER % unit + body)
    return path


def main(argv=None):
    unit, original, resolved = argv if argv is not None else sys.argv[1:]
    path = write(unit, Path(original).read_text(), Path(resolved).read_text())
    print(path)


if __name__ == "__main__":
    main()

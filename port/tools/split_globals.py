# SPDX-License-Identifier: AGPL-3.0-or-later
"""Put global data that was split in one-word globals back together.

The decompilation's data files define one global per label, so a pair of numbers that a unit reads as one object (`extern LM g_2bbb60;`, the range 0 to
1) can be two globals: `float g_2bbb60 = 0.0f;` and the word after it. On the console they are neighbours again once linked. A host's linker puts
them anywhere, and the unit reads its upper bound from an unrelated global. `join_split_globals` finds the one-word globals that some unit declares with a
larger type and makes one object of them and of the numbers that follow them without a gap in retail; the names stay, as aliases inside it."""
import re

SCALAR = r"(?:unsigned int|int|float|u32|s32|f32)"
DEFINITION = re.compile(r"// data-ok: retail's bytes at 0X([0-9A-F]+)\n(%s) (\w+)((?:\[\d+\])?) = ([^;]*);\n" % SCALAR)
WORD_TYPE = re.compile(r"(?:(?:const|volatile|extern)\s+)*(?:unsigned int|unsigned|int|float|long|u32|s32|f32|b32|bool)$")
DECLARATION = re.compile(r"^\s*extern\s+(?:\"C\"\s+)?((?:(?:const|volatile|struct|unsigned|signed)\s+)*\w+)\s+(\w+)((?:\[[^\]]*\])*)\s*;", re.MULTILINE)
WORD = 4

ALIAS_MACRO = """#if defined(__APPLE__)
#define SLY2_SPLIT_SYMBOL(name) "_" #name
#else
#define SLY2_SPLIT_SYMBOL(name) #name
#endif
#define SLY2_SPLIT_ALIAS(name, target, offset) \\
    __asm__(".globl " SLY2_SPLIT_SYMBOL(name) "\\n.set " SLY2_SPLIT_SYMBOL(name) ", " SLY2_SPLIT_SYMBOL(target) "+" #offset)
"""


def names_of_larger_objects(texts):
    """The names some text declares as an array or with a type that is neither a word nor a narrower number."""
    narrow = {"char", "short", "u8", "s8", "u16", "s16"}
    names = set()
    for text in texts:
        for match in DECLARATION.finditer(text):
            kind = match[1].strip()
            if kind.split()[-1] in narrow:
                continue
            if match[3] or not WORD_TYPE.match(kind):
                names.add(match[2])
    return names


def word_count(suffix):
    return int(suffix[1:-1]) if suffix else 1


def join_split_globals(text, larger):
    """(text, names): the data file with every run of adjacent numbers that starts at a one-word global of `larger` as one object."""
    matches = list(DEFINITION.finditer(text))
    pieces, position, joined, index = [], 0, [], 0
    while index < len(matches):
        first = matches[index]
        if first[4] or first[3] not in larger:
            index += 1
            continue
        run = [first]
        for match in matches[index + 1:]:
            previous = run[-1]
            if int(match[1], 16) != int(previous[1], 16) + WORD * word_count(previous[4]) or text[previous.end():match.start()].strip():
                break
            run.append(match)
        index += len(run)
        if len(run) == 1:
            continue
        block = "sly2_host_joined_" + first[3]
        address = int(first[1], 16)
        alignment = 16 if address % 16 == 0 else 8 if address % 8 == 0 else WORD
        lines = ["// host: one object in retail, from 0X%s" % first[1]]
        lines += ["extern %s %s%s;" % (match[2], match[3], match[4]) for match in run]
        lines.append("struct %s_type { %s };" % (block, " ".join("%s member_%d%s;" % (match[2], number, match[4]) for number, match in enumerate(run))))
        lines.append('extern "C" { extern %s_type %s; %s_type %s __attribute__((used, aligned(%d))) = {%s}; }' % (
            block, block, block, block, alignment, ", ".join(match[5] for match in run)))
        lines += ["SLY2_SPLIT_ALIAS(%s, %s, %d);" % (match[3], block, int(match[1], 16) - address) for match in run]
        pieces += [text[position:first.start()], "\n".join(lines) + "\n"]
        position = run[-1].end()
        joined.append(first[3])
    if not joined:
        return text, []
    return ALIAS_MACRO + "".join(pieces) + text[position:], joined


def end_address(match):
    return int(match[1], 16) + WORD * word_count(match[4])


def bring_neighbours(files, larger):
    """Move the numbers that begin a file to the file that ends with a one-word global of `larger` just before them. `files` is {path: text}, changed in
    place."""
    first_definitions = {}
    for path, text in files.items():
        match = re.search(r"// data-ok: retail's bytes at 0X([0-9A-F]+)\n", text)
        if match:
            first_definitions[int(match[1], 16)] = path
    for path in list(files):
        matches = list(DEFINITION.finditer(files[path]))
        if not matches or files[path][matches[-1].end():].strip() or matches[-1][4] or matches[-1][3] not in larger:
            continue
        neighbour = first_definitions.get(end_address(matches[-1]))
        if neighbour is None or neighbour == path:
            continue
        address, moved = end_address(matches[-1]), []
        for match in DEFINITION.finditer(files[neighbour]):
            if int(match[1], 16) != address:
                break
            moved.append(match)
            address = end_address(match)
        if moved:
            text = files[neighbour]
            files[path] = files[path].rstrip("\n") + "\n\n" + text[moved[0].start():moved[-1].end()]
            files[neighbour] = (text[:moved[0].start()] + "".join("extern %s %s%s;\n" % (match[2], match[3], match[4]) for match in moved)
                                + text[moved[-1].end():])


def join_all(staged_root):
    """Rewrite the staged data files; the names that start a joined object."""
    sources = [path for path in (staged_root / "src").rglob("*") if path.suffix in (".c", ".cpp")] + list((staged_root / "include").glob("*.h"))
    larger = names_of_larger_objects(path.read_text(errors="replace") for path in sources)
    before = {path: path.read_text(errors="replace") for path in sorted((staged_root / "src" / "data").glob("*.cpp"))}
    files = dict(before)
    bring_neighbours(files, larger)
    joined = []
    for path in files:
        files[path], names = join_split_globals(files[path], larger)
        joined += names
        if files[path] != before[path]:
            path.write_text(files[path])
    return joined

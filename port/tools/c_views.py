# SPDX-License-Identifier: AGPL-3.0-or-later
"""The C views of the staged Sly 2 classes, laid out as the C++ compiler lays out the classes themselves.

A class of the game derives from others and has virtual functions, which C cannot say, so the headers give a C source a flat
struct instead: padding up to the class's first own field, then its fields. On the console both agree. On a host the padding is
retail's and the class is wider (a vtable pointer first, 8-byte pointers), so a C unit would read other fields than the C++ units
write. This rewrites each such struct of the staged headers for C: every field sits where the host's C++ compiler puts the class
member of the same name. A view under a name of its own (SLYVIEW of SLY) follows the class it is named after.

The offsets are clang's own (-fdump-record-layouts). A field the class does not name is placed by the retail offset its comment or its
name (`unknown_0x44`) gives, next to the member that retail has there; without one it follows the field before it.
"""
import bisect
import collections
import concurrent.futures
import os
import re

import object_cache

RECORD_LINE = re.compile(r"^\s*(\d+)(?::(\d+)-\d+)? \|( +)(.*?)\s*$")
STRUCT = re.compile(r"^struct (\w+)(\s+[A-Z]+_BASE)?\s*\{|^([A-Z]+_CLASS)\((\w+)(,[^;{}()]*)\)", re.MULTILINE)  # GOAL_CLASS(name, base, fields)
ANNOTATED = re.compile(r"/\*\s*0x([0-9A-Fa-f]+)\s*\*/\s+[^;]*?\b(\w+)\s*(?:\[[^\]]*\]\s*)*;")
VTABLE_NAMES = ("vt", "vtable")  # a view's name for the vtable pointer, which the class itself does not name: a host has it first
NAMED_BY_OFFSET = re.compile(r"(?:unknown|field)_0x([0-9A-Fa-f]+)$")
DECLARED = "_declared"
VIEW_NAMES = {"BENTLEYVIEW": "BENTLEY", "STEPGUARDVIEW": "STEPGUARD", "ZONEGUARDVIEW": "ZONEGUARD"}

Layout = collections.namedtuple("Layout", "size align members polymorphic")  # members: name -> offset


def parse_layouts(dump):
    """{struct: Layout} of a -fdump-record-layouts text. The members are those `object.name` reaches: the struct's own, its bases'
    and those of its anonymous unions and structs. A member hides one of the same name in a base."""
    found = {}
    for block in dump.split("*** Dumping AST Record Layout")[1:]:
        lines = block.strip("\n").split("\n")
        head = re.match(r"\s*0 \| (?:struct|class) (\w+)(?: \(empty\))?\s*$", lines[0])
        size = re.search(r"sizeof=(\d+)", block)
        align = re.search(r"\balign=(\d+)", block)
        if not head or not size:
            continue
        members, open_levels = {}, {1}  # the indents whose lines are reachable by name
        base_levels, base_depths = set(), {}  # the indents a base opened, and how many bases up each member is
        for line in lines[1:]:
            match = RECORD_LINE.match(line)
            if not match:
                continue
            depth, text = len(match.group(3)), match.group(4)
            level = (depth + 1) // 2
            open_levels = {known for known in open_levels if known < level}
            base_levels &= open_levels
            if level - 1 not in open_levels:
                continue
            is_base = re.search(r"\((?:primary )?(?:virtual )?base\)|\(base\)", text)
            if is_base or re.search(r"\((?:anonymous|unnamed)[^)]*\)$", text):
                open_levels.add(level)
                if is_base:
                    base_levels.add(level)
                continue
            name = re.search(r"(\w+)$", text)
            if name and " " in text and match.group(2) is None and "vtable pointer" not in text:
                member = name.group(1)
                if len(base_levels) < base_depths.get(member, len(base_levels) + 1):
                    members[member], base_depths[member] = int(match.group(1)), len(base_levels)
        found[head.group(1)] = Layout(int(size.group(1)), int(align.group(1)), members, "vtable pointer)" in block)
    return found


def dump_layouts(clang, include, source_directory, header, language):
    """The layouts one header gives in C or C++; empty when it does not compile in that language."""
    flags = ["-x", "c", "-std=gnu89"] if language == "c" else ["-x", "c++", "-std=gnu++98", "-fno-rtti", "-fno-exceptions"]
    source = '#include "sly2.h"\n#include "%s"\n' % header

    def dump(option, text):
        return object_cache.output_of_text([clang, "-fsyntax-only", "-w", "-Xclang", option, "-I", str(include), "-I", str(source_directory), *flags, "-"], text)

    # Laid out as soon as its body closes, a struct misses the alignment an attribute after the body gives it: that pass only names the structs,
    # and the second lays each out when its size is asked for.
    _, complete = dump("-fdump-record-layouts-complete", source)
    names = parse_layouts(complete)
    sizes = "".join("typedef char host_size_of_%s[sizeof(struct %s)];\n" % (name, name) for name in sorted(names) if not name.startswith("__"))  # not clang's own
    status, layouts = dump("-fdump-record-layouts", source + sizes)
    return parse_layouts(layouts) if status == 0 else {}


def body_end(text, start):
    """The offset after the `;` of the struct whose body opens before `start`."""
    depth = 1
    while depth and start < len(text):
        depth += {"{": 1, "}": -1}.get(text[start], 0)
        start += 1
    return text.index(";", start) + 1


def without_comment_code(text):
    """The text with each comment that is not a bare offset blanked, so that prose is not taken for members."""
    return re.sub(r"/\*(?!\s*0x[0-9A-Fa-f]+\s*\*/).*?\*/", lambda match: re.sub(r"[^\n]", " ", match.group(0)), text, flags=re.DOTALL)


def retail_offsets(body):
    """{member: retail offset} from the comments of a struct's body and from names that carry one."""
    offsets = {}
    for match in ANNOTATED.finditer(body):
        offsets.setdefault(match.group(2), int(match.group(1), 16))
    return offsets


def retail_of(name, annotated):
    if name in annotated:
        return annotated[name]
    match = NAMED_BY_OFFSET.search(name)
    return int(match.group(1), 16) if match else None


def host_offset(retail, class_retail, layout):
    """Where a host has the byte retail has at `retail` of the class: at that member, or as far after the nearest one before it."""
    known = sorted((offset, layout.members[name]) for name, offset in class_retail.items() if name in layout.members)
    position = bisect.bisect_right([offset for offset, _ in known], retail) - 1
    if position < 0:
        return None
    base, host = known[position]
    same = [value for offset, value in known if offset == base]
    return min(same) + retail - base


def view_text(name, layout, places):
    """The C definition of the struct: a union of one packed slot per field, each behind the padding that puts it in its place."""
    declared = name + DECLARED
    lines = ["#ifndef __cplusplus", "/* host: laid out as the C++ class (port/tools/c_views.py) */", "struct %s {" % name, "    union {",
             "        u8 host_size[%d];" % layout.size]
    lines += ["        struct { u8 host_pad_%s[%d]; __typeof__(((struct %s *)0)->%s) %s; } __attribute__((packed));" % (member, offset, declared, member, member)
              for member, offset in places]
    lines += ["    };", "} __attribute__((aligned(%d)));" % layout.align, "#endif"]
    return "\n".join(lines)


def rewrite_header(text, c_layouts, class_layouts, class_retail, used=None):
    """(text with the C views that differ from their class replaced, [(struct, fields placed by a guess)]). A field the class does not
    name is left out when `used`, the names the C sources mention, lacks it: it is padding."""
    rewritten = []
    for match in reversed(list(STRUCT.finditer(text))):
        name = match.group(1) or match.group(4)
        base = VIEW_NAMES.get(name, name[:-4] if name.endswith("VIEW") else name)
        view, layout = c_layouts.get(name), class_layouts.get(base)
        if view is None or layout is None or (view.size == layout.size and all(layout.members.get(member, offset) == offset
                                                                              for member, offset in view.members.items())):
            continue
        end = match.end() if match.group(3) else body_end(text, match.end())
        annotated = retail_offsets(without_comment_code(text[match.end():end]))
        places, guessed, shift = [], [], 0
        for member, offset in sorted(view.members.items(), key=lambda item: item[1]):
            place = layout.members.get(member)
            if place is None and member in VTABLE_NAMES and layout.polymorphic:
                place = 0
            if place is None:
                if used is not None and member not in used:
                    continue
                retail = retail_of(member, annotated)
                place = host_offset(retail, class_retail.get(base, {}), layout) if retail is not None else None
                if place is None:
                    place = offset + shift
                guessed.append(member)
            shift = place - offset
            places.append((member, place))
        opening = match.group(0)
        declared = opening.replace(name, name + DECLARED, 1)
        text = (text[:match.start()] + "#ifdef __cplusplus\n%s\n#else\n%s\n#endif\n" % (opening, declared) + text[match.end():end]
                + "\n" + view_text(name, layout, places) + text[end:])
        rewritten.append((name, guessed))
    return text, rewritten


def class_retail_offsets(include, cplusplus_view):
    """{class: {member: retail offset}} of the headers' C++ classes, the members of their bases included."""
    own, bases = {}, {}
    for header in sorted(include.glob("*.h")):
        if header.stem.endswith("view"):
            continue
        text = without_comment_code(cplusplus_view(header.read_text(errors="replace")))
        for match in re.finditer(r"^struct (\w+)\s*(?::\s*(?:public\s+)?(\w+)[^{;]*)?\{", text, re.MULTILINE):
            if match.group(1) not in own or match.group(2):
                own[match.group(1)] = retail_offsets(text[match.end():body_end(text, match.end())])
                if match.group(2):
                    bases[match.group(1)] = match.group(2)
    full = {}
    for name in own:
        merged, current = {}, name
        while current in own:
            merged = {**own[current], **merged}
            current = bases.get(current)
        full[name] = merged
    return full


def align_c_views(staged_root, clang, cplusplus_view):
    """Rewrite the staged headers' C views; returns {header: [(struct, guessed fields)]}. `cplusplus_view` gives a header's text as a
    C++ compile sees it (stage_sly2). A view may hold another by value, so the
    comparison is repeated until nothing differs."""
    include, source_directory = staged_root / "include", staged_root / "src"
    headers = sorted(path.name for path in include.glob("*.h"))
    result = collections.defaultdict(list)
    used = set()  # the names the C sources mention
    for unit in source_directory.rglob("*.c"):
        used |= set(re.findall(r"\b[A-Za-z_]\w*", unit.read_text(errors="replace")))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        class_layouts = {}
        classes = [header for header in headers if not header.endswith("view.h")]
        for layouts in pool.map(lambda header: dump_layouts(clang, include, source_directory, header, "c++"), classes):
            for name, layout in layouts.items():
                class_layouts.setdefault(name, layout)
        class_retail = class_retail_offsets(include, cplusplus_view)
        done = set()
        for _ in range(4):
            changed = {}
            for header, layouts in zip(headers, pool.map(lambda name: dump_layouts(clang, include, source_directory, name, "c"), headers)):
                text, rewritten = rewrite_header((include / header).read_text(), {name: layout for name, layout in layouts.items() if name not in done},
                                                 class_layouts, class_retail, used)
                if rewritten:
                    changed[header] = text
                    result[header] += rewritten
            for header, text in changed.items():
                (include / header).write_text(text)
                done |= {name for name, _ in result[header]}
            if not changed:
                break
    return dict(result)

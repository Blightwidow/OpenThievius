# SPDX-License-Identifier: AGPL-3.0-or-later
"""The parts of the staged Sly 2 player, laid out for a host.

The player (JT) holds its jump, its attachment, its binoculars and four more parts in place. Each part has a struct of its own, JT names
the same words flat, and some functions reach either by adding a retail offset. On the console the three agree. On a host a part is wider
than retail's (8-byte pointers), so it ran into JT's other fields and none of the three saw the same word.

This gives each part storage of its own in JT, of the size the host's compiler gives the part's struct, and puts JT's names for a part's words
where that struct has them. The structs some units declare for themselves (VIEWS) and the retail offsets written out in code (RAW_OFFSETS)
follow the same map. The map comes from the offsets the headers' comments give and from clang's record layouts (c_views.py), and
an offset it cannot place is an error, not a guess.
"""
import bisect
import collections
import re

import c_views

POINTER_SIZE = 8
VTABLE_OFFSET = 0xC  # of every class of the game in retail
POINTER_WORDS = ("sptr", "__INTPTR_TYPE__")
RETAIL_POINTER_SIZE = 4
STORAGE_ALIGNMENT = 16
FIELD = re.compile(r"/\*\s*0x([0-9A-Fa-f]+)\s*\*/\s+([^;{}()]*?)\b(\w+)\s*((?:\[[^\]]*\]\s*)*);")
OFFSET_CHECK = re.compile(r"SLY2_OFFSET_CHECK\((\w+), (\w+), 0x([0-9A-Fa-f]+)\)")
PADDING = re.compile(r"\bu8\s+(unknown_0x([0-9A-Fa-f]+))\s*\[[^\]]*\]\s*;")

Field = collections.namedtuple("Field", "retail type name array")
Nested = collections.namedtuple("Nested", "member file struct stride count")  # a member that is itself laid out by a struct, or an array of them
Part = collections.namedtuple("Part", "member file struct start end accessors nested tail")
View = collections.namedtuple("View", "file struct part")
RawOffset = collections.namedtuple("RawOffset", "file pattern owner")  # pattern: groups `offset` and, where the access is typed, `type`

BINOCULARS = "cnvo-steppipe/bevy_player_p15_binoc_default_file.cpp"
JUMP = "new_1942f0/StartJmpDirectionAseg_file.cpp"
PARTS = (
    Part("partJmp", "jmp.h", "JMP", 0x2C0, 0x4C0, {"PvJmp": 0}, (Nested("landing", "jmp.h", "LANDING", 0, 1),), 0),
    Part("partAttach", "attach.h", "ATTACH", 0x4C0, 0x9E0, {"PvAttach": 0, "PvAttachCarry": 0x440},
         (Nested("carry", "carrypart.h", "CARRYPART", 0, 1),), 0),
    Part("partSafePoints", "jp-stepzap/AddSafePointOnMember_file.cpp", "SPL", 0x9E0, 0xDF0, {"PvPart9E0": 0}, (), 0),
    Part("partBinoc", BINOCULARS, "BINOC", 0xF00, 0xF50, {"PvBinoc": 0, "PvBinocHud": 0x24}, (Nested("hud", BINOCULARS, "BINOCHUD", 0, 1),), 0),
    Part("partPipe", "jtpipe.h", "JTPIPE", 0xF50, 0xFD0, {"PvPipe": 0}, (Nested("aent", "jtpipe.h", "PIPEBLENDENTRY", 0x10, 2),), 0),
    Part("partVjoy", "new_13f888/new_13f888_144638.cpp", "Act_144640", 0xFD0, 0x1000, {"PvVjoy": 0}, (), 0),
    Part("partCarryThrow", "carrythrow.h", "CARRYTHROW", 0x11B0, 0x12F0, {"PvCarry": 0}, (), 16),  # CARRYTHROWARC adds a time after it
)
VIEWS = (
    View("new_1942f0/SetJmpState.cpp", "JMPSTATE", "partJmp"),
    View(JUMP, "JMPSTEER", "partJmp"),
    View(JUMP, "JMP_ASEGS", "partJmp"),
    View(JUMP, "JMPBOX", "partJmp"),
    View("jt-alo/GetAttachCpdefi.cpp", "ATTACH", "partAttach"),
    View("new_19e110/UpdateJtActivePipe.cpp", "JTPIPE", "partPipe"),
    View("cnvo-steppipe/InitJtPipe.cpp", "JtPipe", "partPipe"),
    View("cnvo-steppipe/PostJtLoadPipe.cpp", "JTPIPEBLEND", "partPipe"),
    View("new_21f188/new_21f188_220498.cpp", "CARRYTHROWSTATE", "partCarryThrow"),
)
OFFSET = r"(?P<offset>0x[0-9A-Fa-f]+|\d+)\b"
MOTION = "new_190c58/UpdateAttachMotion.cpp"
RAW_OFFSETS = (
    RawOffset("jt-alo/SetJtState.cpp", r"\bFIELD\((?P<type>[^,()]+), " + OFFSET, "SLY"),
    RawOffset("jt-alo/SetJtState.cpp", r"\(char \*\)pjt \+ " + OFFSET, "SLY"),
    RawOffset("mpeg-memcard/UpdateMurray.cpp", r"\(char \*\)self \+ " + OFFSET, "MURRAY"),
    RawOffset("mpeg-memcard/fun_001b5990.cpp", r"\(char \*\)pmurray \+ " + OFFSET, "MURRAY"),
    RawOffset("bbmark-blend/PresetBentleyAccel.cpp", r"\(char \*\)pbentley \+ " + OFFSET, "BENTLEY"),
    RawOffset("new_13f888/fun_001421a0.cpp", r"\barg0 \+ " + OFFSET, "JT"),
    RawOffset("stepguard-jsg/AddJsgContext_file.cpp", r"\(char \*\)pseqnode->psubject \+ " + OFFSET, "JT"),
    RawOffset("jt-alo/GetAttachCpdefi.cpp", r"\(char \*\)pattach->pso \+ " + OFFSET, "JT"),
    RawOffset("new_19e110/UpdateJtActivePipe.cpp", r"\bpjt0 \+ " + OFFSET, "JT"),
    RawOffset("new_19e110/UpdateJtActivePipe.cpp", r"\(char \*\)pjtpipe->pjt \+ " + OFFSET, "JT"),
    RawOffset(MOTION, r"\bFIELD\((?P<type>[^,()]+), pattach, " + OFFSET, "partAttach"),
    RawOffset(MOTION, r"\bFIELD\((?P<type>[^,()]+), (?:pjt|pattach->pjt), " + OFFSET, "JT"),
    RawOffset(MOTION, r"\bFIELD\((?P<type>[^,()]+), psly, " + OFFSET, "SLY"),
    RawOffset(JUMP, r"\bF\(jmp, char \*, 0\) \+ " + OFFSET, "JT"),
    RawOffset(JUMP, r"\bF\(jmp, (?P<type>[^,()]+), " + OFFSET, "partJmp"),
    RawOffset(JUMP, r"\bjmp \+ " + OFFSET, "partJmp"),
    RawOffset(JUMP, r"\bF\(F\(jmp, char \*, 0\), (?P<type>[^,()]+), " + OFFSET, "JT"),
    RawOffset(JUMP, r"\bF\((?:lo|body), (?P<type>[^,()]+), " + OFFSET, "JT"),
    RawOffset(JUMP, r"\bF\(carrier, (?P<type>[^,()]+), " + OFFSET, "SLY"),
    RawOffset(JUMP, r"\bcarrier \+ " + OFFSET, "JT"),
    RawOffset(JUMP, r"\(char \*\)pjmp->pjt \+ " + OFFSET, "JT"),
    RawOffset(JUMP, r"\blo \+ " + OFFSET, "JT"),
)
CLASS_HEADERS = {"JT": "jt.h", "SLY": "sly.h", "MURRAY": "murray.h", "BENTLEY": "bentley.h"}


class OffsetMap:
    """Where a host has each byte retail has at an offset of a struct."""

    def __init__(self, places, size, vtable=None):
        self.places = dict(places)  # {retail offset: (host offset, whether a pointer is there)}
        self.size = size
        self.vtable = vtable  # the retail offset of a class's vtable pointer, which a host has first
        self.known = sorted(self.places)

    def place(self, retail):
        """The host offset: a member's own, or as far after the nearest one before it as retail has it."""
        if retail == self.vtable:
            return 0
        position = bisect.bisect_right(self.known, retail) - 1
        if position < 0:
            raise ValueError("retail offset 0x%X lies before every known member" % retail)
        base = self.known[position]
        host, pointer = self.places[base]
        past = retail - base
        if pointer and past:
            if past < RETAIL_POINTER_SIZE:
                raise ValueError("retail offset 0x%X lies inside a pointer" % retail)
            past += POINTER_SIZE - RETAIL_POINTER_SIZE
        host += past
        if position + 1 < len(self.known) and host >= self.places[self.known[position + 1]][0]:
            raise ValueError("retail offset 0x%X does not fit before the member at 0x%X" % (retail, self.known[position + 1]))
        return host

    def is_pointer(self, retail):
        return self.places.get(retail, (0, False))[1]


def array_length(array):
    """The number of elements of a declarator's one constant dimension; 0 without one."""
    match = re.fullmatch(r"\s*\[\s*(0x[0-9A-Fa-f]+|\d+)\s*\]\s*", array)
    return int(match.group(1), 0) if match else 0


def struct_body(text, name):
    """(start of the definition, start of its body, end after the `;`) of a struct, or None."""
    match = re.search(r"^struct %s\b[^;{}]*\{" % re.escape(name), text, re.MULTILINE)
    return (match.start(), match.end(), c_views.body_end(text, match.end())) if match else None


def struct_fields(body):
    return [Field(int(match.group(1), 16), match.group(2).strip(), match.group(3), match.group(4).strip()) for match in FIELD.finditer(body)]


def is_pointer(field):
    return field.type.endswith("*") or field.type in POINTER_WORDS


def slot_type(field, places, retail):
    """The type of another name for a part's word: a 32-bit word of an address is read whole. A pointer where the part has none is an error."""
    if is_pointer(field) and not places.is_pointer(retail):
        raise ValueError("%s is a pointer at 0x%X, where the part's struct names none" % (field.name, retail))
    return "__INTPTR_TYPE__" if places.is_pointer(retail) and field.type in ("int", "s32", "u32") else field.type


def member_places(body, members):
    """{retail offset: (host offset, pointer)} of a struct's annotated members and named padding; each element of a pointer array counts."""
    places = {}
    for match in PADDING.finditer(body):
        if match.group(1) in members:
            places[int(match.group(2), 16)] = (members[match.group(1)], False)
    for field in struct_fields(body):
        if field.name not in members:
            continue
        for index in range(max(1, array_length(field.array)) if is_pointer(field) else 1):
            places[field.retail + index * RETAIL_POINTER_SIZE] = (members[field.name] + index * POINTER_SIZE, is_pointer(field))
    return places


class Layouts:
    """The layouts of the staged tree's structs, by the file that declares them."""

    def __init__(self, staged_root, clang):
        self.staged_root, self.clang, self.found = staged_root, clang, {}

    def path(self, file):
        return self.staged_root / ("include" if file.endswith(".h") else "src") / file

    def text(self, file):
        return c_views.without_comment_code(self.path(file).read_text())

    def layout(self, file, struct):
        if file not in self.found:
            self.found[file] = c_views.dump_layouts(self.clang, self.staged_root / "include", self.staged_root / "src", file, "c++")
        if struct not in self.found[file]:
            raise ValueError("no host layout of %s in %s" % (struct, file))
        return self.found[file][struct]

    def struct_places(self, file, struct):
        text = self.text(file)
        bounds = struct_body(text, struct)
        if bounds is None:
            raise ValueError("%s does not define %s" % (file, struct))
        return member_places(text[bounds[1]:bounds[2]], self.layout(file, struct).members)


def part_map(layouts, part):
    """The OffsetMap of a part, the structs it holds by value included."""
    layout = layouts.layout(part.file, part.struct)
    places = layouts.struct_places(part.file, part.struct)
    text = layouts.text(part.file)
    _, start, end = struct_body(text, part.struct)
    retail_of = {field.name: field.retail for field in struct_fields(text[start:end])}
    for nested in part.nested:
        inner = layouts.struct_places(nested.file, nested.struct)
        size = layouts.layout(nested.file, nested.struct).size
        for index in range(nested.count):
            for retail, (host, pointer) in inner.items():
                places[retail_of[nested.member] + index * nested.stride + retail] = (layout.members[nested.member] + index * size + host, pointer)
    return OffsetMap(places, layout.size + part.tail)


def slot(field, host, retail):
    """One of JT's names for a word of a part: the field behind the padding that puts it in its place (on lines class_offset_units reads)."""
    padding = ["            u8 host_pad_%s[%d];" % (field.name, host)] if host else []
    return ["        struct {", *padding, "            /* 0x%X */ %s %s%s;" % (retail, field.type, field.name, field.array),
            "        } __attribute__((packed));"]


def part_text(part, places, flat):
    """The union that replaces JT's flat fields of a part. The words the part's struct names and JT does not get a name here too, so that an
    option finds them by their retail offset."""
    size = -(-places.size // STORAGE_ALIGNMENT) * STORAGE_ALIGNMENT
    lines = ["    union {", "        u8 %s[%d] __attribute__((aligned(%d)));" % (part.member, size, STORAGE_ALIGNMENT)]
    named = set()
    for field in flat:
        relative = field.retail - part.start
        lines += slot(field._replace(type=slot_type(field, places, relative)), places.place(relative), field.retail)
        named.add(relative)
    for relative in places.known:
        if places.is_pointer(relative) and relative not in named:
            unnamed = Field(part.start + relative, "void *", "host_%s_0x%X" % (part.member, relative), "")
            lines += slot(unnamed, places.place(relative), unnamed.retail)
    return "\n".join([*lines, "    };"])


def rewrite_player(text, maps):
    """The player's header with each part's flat fields replaced; `maps`: [(Part, OffsetMap)]."""
    text = c_views.without_comment_code(text)
    for part, places in maps:
        _, start, end = struct_body(text, "JT")
        inside = [match for pattern, group in ((FIELD, 1), (PADDING, 2)) for match in pattern.finditer(text, start, end)
                  if part.start <= int(match.group(group), 16) < part.end]
        if not inside:
            raise ValueError("JT has no field between 0x%X and 0x%X" % (part.start, part.end))
        first, last = min(match.start() for match in inside), max(match.end() for match in inside)
        if "#" in text[first:last]:
            raise ValueError("a preprocessor line among JT's fields of %s" % part.member)
        text = text[:first] + part_text(part, places, struct_fields(text[first:last])).lstrip() + text[last:]
        for name, retail in part.accessors.items():
            host = places.place(retail)
            text, count = re.subn(r"(void \*%s\(\) \{ return )[^;]*;" % name, r"\g<1>%s;" % (part.member + (" + %d" % host if host else "")), text)
            if count != 1:
                raise ValueError("%d definitions of %s" % (count, name))
    return text


def rewrite_view(text, struct, places, size):
    """The unit with its own struct for a part laid out by the part's map; every field must carry its retail offset."""
    clean = c_views.without_comment_code(text)
    bounds = struct_body(clean, struct)
    if bounds is None:
        raise ValueError("no struct %s" % struct)
    begin, body, end = bounds
    fields = struct_fields(clean[body:end])
    lines = ["struct %s {" % struct, "    union {", "        u8 host_size[%d];" % size]
    for field in fields:
        lines += slot(field._replace(type=slot_type(field, places, field.retail)), places.place(field.retail), field.retail)
    return clean[:begin] + "\n".join([*lines, "    };", "} __attribute__((aligned(%d)));" % STORAGE_ALIGNMENT]) + clean[end:]


def rewrite_raw_offsets(text, pattern, places):
    """(text with the retail offsets the pattern finds moved to the host's, their number). A pointer read as an int is read whole."""
    def moved(match):
        retail = int(match.group("offset"), 0)
        whole, begin = match.group(0), match.start()
        result = whole[:match.start("offset") - begin] + str(places.place(retail)) + whole[match.end("offset") - begin:]
        if match.groupdict().get("type") in ("int", "s32") and places.is_pointer(retail):
            result = whole[:match.start("type") - begin] + "__INTPTR_TYPE__" + result[match.end("type") - begin:]
        return result
    return re.subn(pattern, moved, text)


def checked_places(staged_root, name, body, members):
    """member_places of the members whose offset a header asserts instead of saying it in a comment."""
    places = {}
    for header in sorted((staged_root / "include").glob("*.h")):
        for struct, member, retail in OFFSET_CHECK.findall(header.read_text(errors="replace")):
            if struct == name and member in members:
                places[int(retail, 16)] = (members[member], re.search(r"\*\s*%s\s*;" % member, body) is not None)
    return places


def class_texts(staged_root, cplusplus_view):
    """{struct: (its base or None, its body)} of the staged headers, as a C++ compile sees them."""
    texts = {}
    for header in sorted((staged_root / "include").glob("*.h")):
        if not header.stem.endswith("view"):
            text = c_views.without_comment_code(cplusplus_view(header.read_text(errors="replace")))
            for match in re.finditer(r"^struct (\w+)\s*(?::\s*(?:public\s+)?(\w+)[^{;]*)?\{", text, re.MULTILINE):
                if match.group(1) not in texts or match.group(2):
                    texts[match.group(1)] = (match.group(2), text[match.end():c_views.body_end(text, match.end())])
    return texts


def class_map(layouts, name, texts, header):
    """The OffsetMap of a class, the members of its bases included; `texts`: class_texts."""
    layout = layouts.layout(header, name)
    places, current = {}, name
    while current in texts:
        base, body = texts[current]
        places = {**checked_places(layouts.staged_root, current, body, layout.members), **member_places(body, layout.members), **places}
        current = base
    return OffsetMap({retail: place for retail, place in places.items() if retail != VTABLE_OFFSET}, layout.size, VTABLE_OFFSET)


def lay_out_parts(staged_root, clang, cplusplus_view):
    """Rewrite the staged player and everything that reaches into its parts; the number of retail offsets moved."""
    layouts = Layouts(staged_root, clang)
    if not layouts.path("jt.h").exists() or any(not layouts.path(part.file).exists() for part in PARTS):
        return 0
    maps = [(part, part_map(layouts, part)) for part in PARTS]
    by_name = {part.member: places for part, places in maps}
    for view in VIEWS:
        path = layouts.path(view.file)
        path.write_text(rewrite_view(path.read_text(), view.struct, by_name[view.part], by_name[view.part].size))
    layouts.path("jt.h").write_text(rewrite_player(layouts.path("jt.h").read_text(), maps))
    layouts.found.clear()
    texts = class_texts(staged_root, cplusplus_view)
    count = 0
    for file, pattern, owner in RAW_OFFSETS:
        if owner not in by_name:
            by_name[owner] = class_map(layouts, owner, texts, CLASS_HEADERS[owner])
        path = layouts.path(file)
        text, moved = rewrite_raw_offsets(path.read_text(), pattern, by_name[owner])
        if not moved:
            raise ValueError("%s: nothing matches %s" % (file, pattern))
        path.write_text(text)
        count += moved
    return count

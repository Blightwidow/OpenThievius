# SPDX-License-Identifier: AGPL-3.0-or-later
"""The structs staged Sly 2 units declare for themselves as views of a class, laid out as the class.

A unit that reads two or three words of its object often declares a struct of its own with padding up to them, at retail's offsets. On a
host the class is wider, so the words are elsewhere. This finds the views the virtual functions take (the vtables say which class a function belongs to),
those named after a class (Blot, JTVIEW, JT_140F90 of BLOT and JT) and those of NAMED_VIEWS, gets each field's retail offset from a compile for a target with 32-bit pointers, and puts the field where the class has the member with that offset.

A view is changed whole or not at all: a field at an offset the class's header does not name leaves the view as it is, and is reported.
"""
import collections
import concurrent.futures
import os
import re
import subprocess

import c_views
import jt_parts

RETAIL_SIZED_TARGET = "arm64_32-apple-watchos"  # 32-bit pointers with the host's vector types
RETAIL_LONG = "-Dlong=long long"  # the console's long has 64 bits
TABLE = re.compile(r"^void \*((?:D_[0-9A-F]{8}(?:_\w+)?|g_vtable\w+))\[\d+\] = \{([^}]*)\}", re.MULTILINE)
TABLE_CLASS = re.compile(r"\{((?:D_[0-9A-F]{8}(?:_\w+)?|g_vtable\w+)), &g_offsets_(\w+)\}")
DEFINITION = re.compile(r"^(?:extern \"C\" )?\w[\w \*]*?[ \*](\w+)\(\s*(?:struct )?(\w+) ?\*\s*\w+[^;{)]*\)\s*\{", re.MULTILINE)
PADDED_STRUCT = re.compile(r"^struct (\w+)\s*\{\s*(?:u8|char|unsigned char) unknown_0x0\[", re.MULTILINE)
# the views of a class that neither a vtable nor their name leads to: (unit, struct): class
NAMED_VIEWS = {
    ("po-screen/JobBlot_AddOptionalJob.cpp", "Blot"): "JOBBLOT",
    ("po-screen/JobBlot_AddRequiredJob.cpp", "Blot"): "JOBBLOT",
    ("screen-font/SetBlotTransform.cpp", "BLOTTRANSFORM"): "BLOT",
    ("sw-button/UpdateSwHudBlots.cpp", "BLOTMOVIE"): "BLOT",
    ("sound/SetAmbPan.c", "AMB_PAN"): "AMB",
}
WORD_TYPES = "int|unsigned|unsigned int|s32|u32"


def base_chain(name, bases):
    chain = []
    while name and name not in chain:
        chain.append(name)
        name = bases.get(name)
    return chain


def common_class(classes, bases):
    """The most derived class that is or is a base of every one of the classes; None without one."""
    chains = [base_chain(name, bases) for name in classes]
    return next((name for name in chains[0] if all(name in chain for chain in chains)), None) if chains else None


def function_classes(tables, table_classes, bases):
    """{virtual function: its class}, from {table: functions} and {table: class}; a function of a table without a class is left out."""
    holders = collections.defaultdict(set)
    for table, functions in tables.items():
        for function in functions:
            holders[function].add(table_classes.get(table))
    return {function: common_class(classes, bases) for function, classes in holders.items() if None not in classes}


def retail_layout(clang, staged_root, path, struct):
    """The members' offsets of a unit's struct with 32-bit pointers; None when that does not compile."""
    language = ["-x", "c", "-std=gnu89"] if path.suffix == ".c" else ["-x", "c++", "-std=gnu++98", "-fno-rtti", "-fno-exceptions"]
    source = path.read_text() + "\ntypedef char host_size_of_view[sizeof(struct %s)];\n" % struct
    includes = [argument for directory in (staged_root / "include", staged_root / "src", path.parent) for argument in ("-I", str(directory))]
    result = subprocess.run([clang, "-target", RETAIL_SIZED_TARGET, "-fsyntax-only", "-w", "-Xclang", "-fdump-record-layouts", RETAIL_LONG,
                             *includes, *language, "-"], input=source, capture_output=True, text=True)
    return c_views.parse_layouts(result.stdout).get(struct)


def named_class(struct, class_headers):
    """The class a view is named after, or None."""
    name = re.sub(r"(?:_?VIEW)?(?:_[0-9A-F]{6})?$", "", struct.upper())
    return name if name in class_headers else None


def is_padding(name):
    return re.match(r"(?:unknown|pad|_pad|char_pad)", name) is not None


def view_text(text, struct, members, places):
    """The unit with the view's fields at the class's offsets. Raises ValueError for a field the class does not name."""
    clean = c_views.without_comment_code(text)
    begin, body, end = jt_parts.struct_body(clean, struct)
    stated = {**{name: c_views.retail_of(name, {}) for name in members if name.startswith("unknown_0x")}, **c_views.retail_offsets(clean[body:end])}
    if all(is_padding(name) for name in members):
        raise ValueError("storage without a field")
    if re.search(r"\bvirtual\b|~|\)\s*(?:const\s*)?[{;]", clean[body:end].replace("(*", "")) or struct + "::" in clean:
        raise ValueError("has functions of its own")
    wrong = next((name for name, retail in stated.items() if members.get(name, retail) != retail), None)
    if wrong:
        raise ValueError("%s is at 0x%X with 32-bit pointers, not where it says" % (wrong, members[wrong]))
    declared = struct + c_views.DECLARED
    lines = ["struct %s {" % struct, "    union {", "        unsigned char host_size[%d];" % places.size]
    for name, retail in sorted(members.items(), key=lambda item: item[1]):
        if is_padding(name):
            continue
        if retail != places.vtable and retail not in places.places:
            raise ValueError("%s at 0x%X, which the class does not name" % (name, retail))
        field_type = "__typeof__(((struct %s *)0)->%s)" % (declared, name)
        if places.is_pointer(retail) and re.search(r"\b(?:%s)\s+%s\s*;" % (WORD_TYPES, name), clean[body:end]):
            field_type = "__INTPTR_TYPE__"
        elif re.search(r"\*\s*%s\s*[;\[]" % name, clean[body:end]) and retail != places.vtable and not places.is_pointer(retail):
            raise ValueError("%s at 0x%X is a pointer, where the class has none" % (name, retail))
        host = places.place(retail)
        padding = "unsigned char host_pad_%s[%d]; " % (name, host) if host else ""
        lines.append("        struct { %s%s %s; } __attribute__((packed));" % (padding, field_type, name))
    declaration = clean[begin:end].replace("struct " + struct, "struct " + declared, 1)
    return clean[:begin] + "\n".join([declaration, *lines, "    };", "} __attribute__((aligned(16)));"]) + clean[end:]


def lay_out_unit_views(staged_root, clang, class_table_text, class_headers, cplusplus_view):
    """Rewrite the views; returns ([(unit, struct, class)], [(unit, struct, why it was left)]). `class_table_text` is the staged unit that maps
    tables to classes and `class_headers` {class: header}."""
    source_directory = staged_root / "src"
    tables = {}
    for unit in sorted((source_directory / "data").glob("*.cpp")):
        for match in TABLE.finditer(unit.read_text(errors="replace")):
            tables[match.group(1)] = re.findall(r"\(void \*\)&?(\w+)", match.group(2))
    texts = jt_parts.class_texts(staged_root, cplusplus_view)
    classes = function_classes(tables, dict(TABLE_CLASS.findall(class_table_text)), {name: base for name, (base, _) in texts.items()})
    wanted = {}
    for unit in sorted(source_directory.rglob("*.c*")):
        if unit.parent.name == "data":
            continue
        text = c_views.without_comment_code(unit.read_text(errors="replace"))
        for match in DEFINITION.finditer(text):
            function, struct = match.groups()
            if function in classes and jt_parts.struct_body(text, struct) and re.search(r"^struct %s\s*\{" % struct, text, re.MULTILINE):
                wanted.setdefault((unit, struct), set()).add(classes[function])
        for struct in PADDED_STRUCT.findall(text):
            name = NAMED_VIEWS.get((unit.relative_to(source_directory).as_posix(), struct)) or named_class(struct, class_headers)
            if name and (unit, struct) not in wanted:
                wanted[unit, struct] = {name}
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        retail = dict(zip(wanted, pool.map(lambda key: retail_layout(clang, staged_root, *key), wanted)))
    layouts, maps, changed, left = jt_parts.Layouts(staged_root, clang), {}, [], []
    for (unit, struct), named in wanted.items():
        relative = str(unit.relative_to(source_directory))
        name = next(iter(named)) if len(named) == 1 else None
        try:
            if name is None or name not in class_headers:
                raise ValueError("no one class")
            if retail[unit, struct] is None:
                raise ValueError("no layout with 32-bit pointers")
            if name not in maps:
                maps[name] = jt_parts.class_map(layouts, name, texts, class_headers[name])
            unit.write_text(view_text(unit.read_text(), struct, retail[unit, struct].members, maps[name]))
            changed.append((relative, struct, name))
        except ValueError as error:
            left.append((relative, struct, "%s: %s" % (name, error)))
    return changed, left

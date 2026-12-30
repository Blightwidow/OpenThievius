#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Give the script bindings pointer-wide variables for the arguments that are objects.

A binding reads its arguments with `RefSetArgsFromSplice(count, args, types, &first, ...)`: a table gives the type of each argument and the reader
stores it behind the pointer that goes with it. A type with 0x2000 set (and neither 0x8000 nor 0x1000) is an object, whose address is one word on the
console, so many sources receive it in an `int`. The reader stores the whole address on a host (stage_sly2.py's edit of RefSetPvsFromSplice), which needs
a variable as wide as a pointer. This pass reads the table of every call and widens the variables of the objects, and the word that receives such a
variable in the definition of the function the binding hands it to (pointer_words.py takes it from there).
"""

import re

READER = re.compile(r"\bRefSetArgsFromSplice\w*\(([^;{}]*)\)\s*;")
TABLE_SYMBOL = re.compile(r"(?:RO|D)_([0-9A-F]{8})")
TABLE = re.compile(r'\b(?:RO|D)_([0-9A-F]{8})\s*(?:\[[^\]]*\])?\s*=\s*\{((?:[\s\d,xXa-fA-F{}]|"(?:\\.|[^"\\])*")*)\};')
TABLE_ITEM = re.compile(r'"((?:\\.|[^"\\])*)"|(?<![\w"])(0[xX][0-9a-fA-F]+|\d+)\b')
POINTER_CAST = re.compile(r"\(\s*(?:const\s+|struct\s+)*\w+\s*\*+\s*\)")
NUMBER = re.compile(r"\b(?:0[xX][0-9a-fA-F]+|\d+)\b")
WORD_TYPES = r"(?:unsigned int|unsigned|int|s32|u32)"


def is_object(kind):
    """Whether the reader stores an argument of this type as the address of an object."""
    return bool(kind & 0x2000) and not kind & 0x9000


def table_words(items):
    """The words of a table as a data file writes them: numbers, and strings where the bytes read as text (0x2030 is "0 ")."""
    words = []
    for match in TABLE_ITEM.finditer(items):
        if match[2]:
            words.append(int(match[2], 0))
            continue
        characters = match[1].encode().decode("unicode_escape").encode("latin-1") + b"\0"
        characters += bytes(-len(characters) % 4)
        words += [int.from_bytes(characters[offset:offset + 4], "little") for offset in range(0, len(characters), 4)]
    return words


def type_tables(texts):
    """{retail address: [types]} of the tables of numbers the sources define."""
    return {match[1]: table_words(match[2]) for text in texts for match in TABLE.finditer(text)}


def types_of(name, body, tables):
    """The types the table a call names holds: a local array with its values, one stored word by word, or a copy of a table of the program; None when neither shows."""
    literal = re.search(r"\b%s\s*\[\w*\]\s*=\s*\{([\s\d,xXa-fA-F]*)\}" % re.escape(name), body)
    if literal:
        return [int(number, 0) for number in NUMBER.findall(literal[1])]
    single = re.search(r"\bint\s+%s\s*=\s*(0[xX][0-9a-fA-F]+|\d+)\s*;" % re.escape(name), body)
    if single:
        return [int(single[1], 0)]
    stored = dict(re.findall(r"\b%s(?:\.\w+)?\[(\d+)\]\s*=\s*(0[xX][0-9a-fA-F]+|\d+)\s*;" % re.escape(name), body))
    if stored:
        return [int(stored.get(str(index), "0"), 0) for index in range(max(map(int, stored)) + 1)]
    symbol = TABLE_SYMBOL.fullmatch(name)
    if symbol is None:
        copied = re.findall(r"\b%s\b[^;=]*=[^;]*?((?:RO|D)_[0-9A-F]{8})" % re.escape(name), body)
        symbol = TABLE_SYMBOL.fullmatch(copied[-1]) if copied else None
    return tables.get(symbol[1]) if symbol else None


def separate_declarations(body):
    """The text with each `int a, b;` of plain variables as a declaration for each."""
    return re.sub(r"(?m)^(\s*)(%s)\s+(\w+(?:\s*,\s*\w+)+)\s*;" % WORD_TYPES,
                  lambda match: match[1] + " ".join("%s %s;" % (match[2], name.strip()) for name in match[3].split(",")), body)


def widen_object_variables(text, tables):
    """(the text with its object arguments in pointer-wide variables, how many were widened, {(function, position)} they are handed to)."""
    count, receivers = 0, set()
    for call in reversed(list(READER.finditer(text))):
        start = text.rfind("\n}", 0, call.start()) + 1
        body, rest = text[start:call.start()], text[call.end():]
        arguments = [argument.strip() for argument in call[1].split(",")]
        if len(arguments) < 4 or not arguments[0].isdigit():
            continue
        kinds = types_of(re.sub(r"^\([^)]*\)\s*", "", arguments[2]).lstrip("&"), body, tables)
        objects = set()
        for kind, argument in zip(kinds or [], arguments[3:]):
            variable = re.fullmatch(r"(?:\([^)]*\)\s*)?&\s*(\w+)", argument)
            if variable is not None and is_object(kind):
                objects.add(variable[1])
        if not objects:
            continue
        body = separate_declarations(body)
        for name in objects:
            body, widened = re.subn(r"(?m)(^\s*|; )%s(\s+%s\s*(?:=[^;,]*)?;)" % (WORD_TYPES, name), r"\1__INTPTR_TYPE__\2", body)
            count += widened
        for use in re.finditer(r"\b(\w+)\(([^(){};]*)\)", POINTER_CAST.sub("", rest.split("\n}")[0])):
            receivers |= {(use[1], position) for position, value in enumerate(use[2].split(",")) if value.strip() in objects}
        text = text[:start] + body + text[call.start():]
    return text, count, receivers


def widen_receivers(text, receivers):
    """The text with the parameters `receivers` ({(function, position)}) names as wide as a pointer in the functions it defines."""
    positions = {}
    for name, position in receivers:
        positions.setdefault(name, set()).add(position)

    def widen(match):
        parameters = match[2].split(",")
        for position in positions[match[1]]:
            if position < len(parameters):
                parameters[position] = re.sub(r"^(\s*)%s(\s+\w+\s*)$" % WORD_TYPES, r"\1__INTPTR_TYPE__\2", parameters[position])
        return "%s(%s)%s" % (match[1], ",".join(parameters), match[3])

    names = "|".join(re.escape(name) for name in sorted(positions))
    return re.sub(r"\b(%s)\(([^(){};]*)\)(\s*\{)" % names, widen, text) if positions else text


def widen_objects(texts):
    """({path: text} of the sources that changed, how many variables were widened) for {path: text} of the whole tree."""
    tables = type_tables(texts.values())
    result, total, receivers = dict(texts), 0, set()
    for path, text in texts.items():
        if "RefSetArgsFromSplice" in text:
            result[path], count, handed = widen_object_variables(text, tables)
            total += count
            receivers |= handed
    result = {path: widen_receivers(text, receivers) for path, text in result.items()}
    return {path: text for path, text in result.items() if text != texts[path]}, total

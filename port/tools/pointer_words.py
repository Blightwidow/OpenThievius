#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Widen the 32-bit words of the decompilation that hold addresses.

On the console an `int` and a pointer are the same register, so one source of the decompilation may declare `void f(int)` where another
defines `void f(GUARD *)`, or walk an object it only knows as an `s32`. A host cuts the address in half there, and no compiler says so: every
source has its own declarations. This pass reads all of them together and settles which parameters, results and local variables are addresses:

* a parameter is one when the function's definition says so. A definition that names it a word is believed unless its body casts it to a pointer
  or hands it to a parameter that is an address; a function the tree does not define is an address where any source says so;
* a result is one when the definition says so, or names a word that another source reads as a pointer, or returns another address;
* a local variable is one when it is cast to a pointer, handed to an address parameter or set from an address result.

Those words become as wide as a pointer in every source, and so do the casts to a word that feed them. A variable whose own address is taken keeps
its size. Widening never loses anything: a true integer in such a place is extended with its sign as before.
"""

import re

import forwarded_arguments

WORD = r"(?:unsigned int|unsigned|int|s32|u32)"
WORDS = {"unsigned int", "unsigned", "int", "s32", "u32"}
WIDE = {"int": "__INTPTR_TYPE__", "s32": "__INTPTR_TYPE__", "u32": "__UINTPTR_TYPE__", "unsigned": "__UINTPTR_TYPE__", "unsigned int": "__UINTPTR_TYPE__"}
ADDRESS_INTEGERS = {"sptr", "uptr", "__INTPTR_TYPE__", "__UINTPTR_TYPE__"}
COMMENT = re.compile(r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|//[^\n]*', re.S)
LOCAL = re.compile(r"(?<=[;{}])(\s*)(%s)(\s+)([A-Za-z_][^;{}*\[]*);" % WORD)
CALL = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
POINTER_THROUGH_WORD = re.compile(r"(?<=\*\))(\s*\(*\s*)\((%s)\)(?=\s*[\w(&])" % WORD)
LEADING_CAST = re.compile(r"\s*\((%s)\)(?=\s*[A-Za-z_(&])" % WORD)
OFFSET = r"(?:\s*[+-]\s*(?:0x[0-9A-Fa-f]+|\d+))?"
ROUNDS = 12


def without_comments(text):
    """The text with comments blanked and every offset unchanged (strings stay, so that `extern "C"` does)."""
    return COMMENT.sub(lambda match: match[0] if match[0][0] == '"' else re.sub(r"[^\n]", " ", match[0]), text)


def base_name(name):
    """The name without the address a whole-file unit adds to tell its declarations of one function apart."""
    return name if name.startswith("func_") else re.sub(r"_[0-9A-F]{5,6}$", "", name)


def place_of(name):
    """(name of the function, parameters its result's address adds) for a name a caller uses: the two forms of result_conventions.py are one function."""
    name = base_name(name)
    for suffix, shift in (("ByValue", 1), ("ByAddress", -1)):
        if name.endswith(suffix) and name != suffix:
            return base_name(name[:-len(suffix)]), shift
    return name, 0


def kind_of(declared):
    """'address', 'word' or 'other' for a parameter or a result as written."""
    if "*" in declared or "[" in declared or "&" in declared:
        return "address"
    kind = forwarded_arguments.split_parameter(declared.strip())[0].replace("const ", "").strip()
    return "address" if kind in ADDRESS_INTEGERS else "word" if kind in WORDS else "other"


def split_arguments(text, start):
    """[(start, end)] of the arguments of the call whose parenthesis opens just before `start`; None when it does not close."""
    depth, begin, spans = 0, start, []
    for match in re.compile(r"[()\[\]{},;]").finditer(text, start):
        mark = match[0]
        if mark == ";":
            return None
        if mark in "([{":
            depth += 1
        elif mark in ")]}" and depth:
            depth -= 1
        elif mark in ")]}":
            if spans or text[begin:match.start()].strip():
                spans.append((begin, match.start()))
            return spans
        elif mark == "," and depth == 0:
            spans.append((begin, match.start()))
            begin = match.end()
    return None


class Function:
    """One declaration or definition: its text spans, and for a definition the word variables and calls of its body."""

    def __init__(self, unit, match):
        text = unit.plain
        self.unit, self.name = unit, match["name"]
        self.key, self.shift = place_of(self.name)  # the shift: how far this form's parameters are from the definition's
        self.result = match["type"].strip()
        self.result_span = match.span("type")
        self.parameters = []  # [kind, name, start, end]
        self.body = None
        written = match["parameters"]
        self.variadic = "..." in written
        if written.strip() not in ("", "void"):
            position = match.start("parameters")
            for part in written.split(","):
                self.parameters.append((kind_of(part), forwarded_arguments.split_parameter(" ".join(part.split()))[1], position, position + len(part)))
                position += len(part) + 1
        if match["end"] != "{":
            return
        end = forwarded_arguments.body_end(text, match.end() - 1)
        if end is None:
            return
        self.body = (match.end() - 1, end)
        body = self.code = text[self.body[0]:end]
        self.variables, self.locals = {}, []  # name: parameter index or None; [(type span, names)]
        for index, (kind, name, _, _) in enumerate(self.parameters):
            if kind == "word" and name:
                self.variables[name] = index
        for found in LOCAL.finditer(body):
            names = [re.match(r"\s*(\w*)", body[start:stop])[1] for start, stop in self.declarators(found)]
            if all(names) and not set(names) & set(self.variables):
                self.locals.append((found.span(2), names))
                self.variables.update(dict.fromkeys(names))
        for name in list(self.variables):
            if re.search(r"(?<!&)&\s*%s\b(?!\s*(?:->|\[))" % name, body) and not re.search(r"[\w)]\s*&\s*%s\b" % name, body):
                del self.variables[name]
        self.locals = [entry for entry in self.locals if all(name in self.variables for name in entry[1])]
        self.calls = []
        for found in CALL.finditer(body):
            if found[1] not in forwarded_arguments.NOT_CALLS:
                spans = split_arguments(body, found.end())
                if spans is not None:
                    self.calls.append((*place_of(found[1]), spans))
        self.cast = {name for name in self.variables
                     if re.search(r"\*\s*\)\s*\(*\s*(?:\(%s\)\s*)?%s\b(?!\s*(?:\*|<<|>>|\[|\())" % (WORD, name), body)}
        self.wide = set()

    @staticmethod
    def declarators(found):
        """The spans of `a = f(x, y), b` in a declaration, split at its own commas."""
        text, spans, depth, begin = found[4], [], 0, 0
        for index, mark in enumerate(text):
            depth += (mark in "([") - (mark in ")]")
            if mark == "," and depth == 0:
                spans.append((begin, index))
                begin = index + 1
        spans.append((begin, len(text)))
        return [(found.start(4) + start, found.start(4) + stop) for start, stop in spans]

    def settle(self, addresses, results):
        """Whether another variable of this definition turned out to hold an address."""
        before = len(self.wide)
        self.wide |= self.cast
        for callee, shift, spans in self.calls:
            for index, (start, stop) in enumerate(spans, shift):
                if (callee, index) in addresses:
                    match = re.fullmatch(r"\s*(?:\(%s\)\s*)?(\w+)%s\s*" % (WORD, OFFSET), self.code[start:stop])
                    if match and match[1] in self.variables:
                        self.wide.add(match[1])
        for name in self.variables:
            if name in self.wide:
                continue
            for match in re.finditer(r"(?<![\w.>])%s\s*=\s*(?:\(%s\)\s*)?(\w+)\s*(\(?)" % (name, WORD), self.code):
                if (match[2] and base_name(match[1]) in results) or (not match[2] and match[1] in self.wide):
                    self.wide.add(name)
        for _, names in self.locals:
            if self.wide & set(names):
                self.wide |= set(names)
        return len(self.wide) != before

    def returns_address(self, results):
        for match in re.finditer(r"\breturn\s+(?:\(%s\)\s*)?(\w+)\s*(\(?)([^;]*);" % WORD, self.code):
            if match[2] and base_name(match[1]) in results and re.fullmatch(r"[^()]*\)\s*", match[3]):
                return True
            if not match[2] and match[1] in self.wide and not match[3].strip():
                return True
        return False


class Unit:
    """One source or shared header. Of a header only what stands at the start of a line counts: the rest are methods."""

    def __init__(self, text, is_header=False):
        self.text, self.plain = text, without_comments(text)
        self.functions = [Function(self, match) for match in forwarded_arguments.SIGNATURE.finditer(self.plain)
                          if match["type"].split()[0] not in forwarded_arguments.KEYWORDS and not (is_header and match["prefix"][:1].isspace())]


def settle_tree(units):
    """({(function, parameter index)} that are addresses, {function} whose result is one)."""
    by_name = {}
    for unit in units:
        for function in unit.functions:
            by_name.setdefault(function.key, []).append(function)
    addresses, results = set(), set()
    open_functions = []
    for key, functions in by_name.items():
        defined = [function for function in functions if function.body]
        if len(defined) > 1:
            continue  # overloads or private functions of one name: their declarations cannot be told apart
        named = {index for function in (defined or functions) for index, parameter in enumerate(function.parameters, function.shift) if parameter[0] == "address"}
        addresses |= {(key, index) for index in named}
        kinds = {kind_of(function.result) for function in functions}
        own = kind_of(defined[0].result) if defined else None
        if own == "address" or (own in (None, "word") and "address" in kinds):
            results.add(key)
        if defined:
            open_functions.append((key, defined[0]))
    single = {id(function) for _, function in open_functions}
    others = [function for functions in by_name.values() for function in functions if function.body and id(function) not in single]
    for _ in range(ROUNDS):
        progress = False
        for key, function in open_functions:
            progress |= function.settle(addresses, results)
            for name in function.wide:
                if function.variables[name] is not None and (key, function.variables[name]) not in addresses:
                    addresses.add((key, function.variables[name]))
                    progress = True
            if key not in results and kind_of(function.result) == "word" and function.returns_address(results):
                results.add(key)
                progress = True
        if not progress:
            break
    for function in others:
        while function.settle(addresses, results):
            pass
        # its declarations cannot be told from its namesake's, so its parameters stay as they are
        function.wide -= {name for name, index in function.variables.items() if index is not None}
    return addresses, results


def widened_unit(unit, addresses, results):
    """(text, words widened)."""
    edits = {}

    def widen(start, end):
        edits[(start, end)] = WIDE[" ".join(unit.plain[start:end].split())]

    def widen_cast(match, offset=0):
        widen(offset + match.start(1), offset + match.end(1))

    for match in POINTER_THROUGH_WORD.finditer(unit.plain):
        widen(*match.span(2))
    for function in unit.functions:
        if function.key in results and function.result in WORDS:
            start = function.result_span[0]
            widen(start, start + len(function.result))
        for index, (kind, _, start, end) in enumerate(function.parameters, function.shift):
            if kind == "word" and (function.key, index) in addresses:
                found = re.compile(r"\b%s\b" % WORD).search(unit.plain, start, end)
                widen(*found.span())
        if not function.body:
            continue
        base = function.body[0]
        for (start, end), names in function.locals:
            if function.wide & set(names):
                widen(base + start, base + end)
        for callee, shift, spans in function.calls:
            for index, (start, stop) in enumerate(spans, shift):
                if (callee, index) in addresses:
                    found = LEADING_CAST.match(function.code, start, stop)
                    if found:
                        widen_cast(found, base)
        for name in function.wide:
            for found in re.finditer(r"(?<![\w.>])%s\s*[+-]?=\s*\((%s)\)(?=\s*[A-Za-z_(&])" % (name, WORD), function.code):
                widen_cast(found, base)
        if function.key in results:
            for found in re.finditer(r"\breturn\s*\(*\((%s)\)(?=\s*[A-Za-z_(&])" % WORD, function.code):
                widen_cast(found, base)
    text = unit.text
    for (start, end), replacement in sorted(edits.items(), reverse=True):
        text = text[:start] + replacement + text[end:]
    return text, len(edits)


def widen_tree(sources, headers):
    """({path: text} of the files that changed, words widened). `sources` and `headers` are {path: text}; no path is in both."""
    units = {path: Unit(text) for path, text in sources.items()}
    units.update({path: Unit(text, is_header=True) for path, text in headers.items()})
    addresses, results = settle_tree(units.values())
    changed, total = {}, 0
    for path, unit in units.items():
        text, count = widened_unit(unit, addresses, results)
        if count:
            changed[path] = text
            total += count
    return changed, total

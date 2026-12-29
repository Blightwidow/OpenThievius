#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Write out the arguments a function of the decompilation hands on in registers.

Retail's wrappers call the function below them first, with the argument registers as they came in, and the decompilation writes such a call
with fewer arguments than the callee takes (`void f(XFM *pxfm, void *pbis) { LoadXfmBaseFromBrx(); ... }`, or even `f(OBSTACLE *)` around a
loader of two). A host passes only what is written. This pass finds the calls that can mean nothing else and completes them:

* the callee is defined with more parameters than this source declares, all the missing ones pointers, integers or quadwords (`QW`,
  which the console passes in one general register);
* the call is the first one of its function, and what it does pass is the function's own first parameters, in order: the registers of the
  missing arguments still hold the function's parameters;
* a parameter the function itself does not declare is added to it (functions with C linkage only: it changes no name), as the callee has it;
  one it declares as a 32-bit integer where the callee takes a pointer becomes an `sptr`.

The declaration of the callee is completed with the types passed. A callee with any other short call in the same source is left alone, since C++
allows it one declaration. `complete_tree` repeats this until nothing changes: a function that gained a parameter is itself a callee.
"""

import re

SIGNATURE = re.compile(
    r"(?m)^(?P<prefix>[ \t]*(?:extern \"C\" )?(?:extern )?)(?P<type>(?:(?:struct |const |unsigned )*\w+)(?:[ \t]*\*+[ \t]*|[ \t]+))(?P<name>\w+)"
    r"\((?P<parameters>[^;{}()]*)\)(?P<gap>[ \t]*(?:/\*[^\n]*?\*/)?\s*)(?P<end>[;{])")
CALL = re.compile(r"\b(\w+)\s*\(")
NOT_CALLS = {"if", "while", "for", "switch", "return", "sizeof", "__builtin_offsetof", "offsetof", "defined"}
INTEGERS = {"int", "s32", "u32", "unsigned", "unsigned int", "long", "s64", "u64", "sptr", "uptr", "short", "s16", "u16", "char", "s8", "u8", "OID"}
# a source without the shared headers has none of their type names
PLAIN = {"s32": "int", "u32": "unsigned int", "unsigned": "unsigned int", "s64": "long long", "u64": "unsigned long long", "sptr": "__INTPTR_TYPE__",
         "uptr": "__UINTPTR_TYPE__", "s16": "short", "u16": "unsigned short", "s8": "signed char", "u8": "unsigned char", "OID": "int"}
QUADWORD = "QW"  # types.h's vector: 128 bits in a general register on the console
KEYWORDS = {"return", "else", "typedef", "new", "delete", "goto", "case"}


def parameters_of(text):
    """The parameters as written, one string each; None for a variadic or an unnamed old-style list this pass cannot count."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S).strip()
    if text in ("", "void"):
        return []
    if "..." in text:
        return None
    return [" ".join(part.split()) for part in text.split(",")]


def split_parameter(parameter):
    """(type, name) of a parameter; the name is '' when it has none."""
    match = re.fullmatch(r"(.*?[\s*])(\w+)", parameter)
    if match is None or match[1].strip() in ("struct", "const", "unsigned", "enum") or (match[2] in INTEGERS and "*" not in match[1]):
        return parameter, ""
    return match[1].strip(), match[2]


def host_type(parameter):
    """The type a missing argument of this parameter is passed as: `void *`, the integer's own, or None when it does not travel in a general register."""
    kind, _ = split_parameter(parameter)
    if "*" in kind or "[" in parameter:
        return "void *"
    if "&" in kind:
        return None
    kind = kind.replace("const ", "").strip()
    if kind == QUADWORD:
        return kind
    return PLAIN.get(kind, kind) if kind in INTEGERS else None


def c_linkage_ranges(text):
    """The spans of the text inside `extern "C" { ... }`."""
    ranges = []
    for match in re.finditer(r'extern "C"\s*\{', text):
        end = body_end(text, match.end() - 1)
        if end is not None:
            ranges.append((match.end(), end))
    return ranges


def body_end(text, start):
    """The index just past the brace that closes the one at `start`."""
    depth = 0
    for match in re.compile(r"[{}]").finditer(text, start):
        depth += 1 if match[0] == "{" else -1
        if depth == 0:
            return match.end()
    return None


class Source:
    """The functions one source declares and defines."""

    def __init__(self, text, is_c):
        self.text = text
        ranges = c_linkage_ranges(text) if not is_c else []
        self.declared, self.defined = {}, {}
        for match in SIGNATURE.finditer(text):
            if match["type"].split()[0] in KEYWORDS:
                continue
            parameters = parameters_of(match["parameters"])
            c_name = is_c or 'extern "C"' in match["prefix"] or any(start <= match.start() < end for start, end in ranges)
            (self.defined if match["end"] == "{" else self.declared).setdefault(match["name"], []).append((match, parameters, c_name))


def definitions(sources):
    """{name: parameters} of the functions with C linkage defined once in the tree."""
    found, twice = {}, set()
    for source in sources.values():
        for name, entries in source.defined.items():
            for _, parameters, c_name in entries:
                if c_name and parameters is not None:
                    if name in found:
                        twice.add(name)
                    found[name] = parameters
    return {name: parameters for name, parameters in found.items() if name not in twice}


def callee_of(name, known):
    """The parameters of the callee, by its name or by the name without the address a whole-file unit adds to tell its declarations apart."""
    return known.get(name) or known.get(re.sub(r"_[0-9A-F]{5,6}$", "", name))


def complete_source(text, is_c, known, header_names):
    """(text, calls completed) with the short calls written out."""
    source = Source(text, is_c)
    edits, completed = [], 0
    for callee, declarations in source.declared.items():
        full = callee_of(callee, known)
        if full is None or callee in source.defined or callee in header_names:
            continue
        declared = declarations[0][1]
        if declared is None or len(declared) >= len(full) or any(entry[1] != declared or not entry[2] for entry in declarations):
            continue
        wanted = [host_type(parameter) for parameter in full]
        if None in wanted[len(declared):]:
            continue
        calls = [match for match in re.finditer(r"\b%s\s*\(" % callee, text)
                 if not any(entry[0].start() <= match.start() < entry[0].end() for entry in declarations)]
        pending, types = [], None
        for call in calls:
            found = forwarded_call(source, text, call, len(declared), wanted, header_names)
            if found is None or (types is not None and found[1] != types):
                pending = None
                break
            types = found[1]
            pending += found[0]
        if not pending:
            continue
        spans = {edit[:2] for edit in edits}
        fresh = [edit for edit in pending if edit[:2] not in spans]
        if len(fresh) != len(pending):
            continue  # another callee already changed the same function: the next round sees the result
        edits += fresh
        completed += len(calls)
        for match, _, _ in declarations:
            edits.append((match.start("parameters"), match.end("parameters"), ", ".join(declared + types)))
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text, completed


def forwarded_call(source, text, call, passed, wanted, header_names):
    """([edit], [type of each argument added]) that completes the call, or None when the registers may hold something else."""
    for name, entries in source.defined.items():
        for match, parameters, c_name in entries:
            start = match.end() - 1
            end = body_end(text, start)
            if end is not None and start < call.start() < end:
                return complete_call(source, text, call, passed, wanted, (name, match, parameters, c_name, len(entries)), header_names)
    return None


def complete_call(source, text, call, passed, wanted, function, header_names):
    missing = wanted[passed:]
    name, match, parameters, c_name, count = function
    if parameters is None:
        return None
    before = re.sub(r"/\*.*?\*/|//[^\n]*", "", text[match.end():call.start()], flags=re.S)
    if re.search(r"[{}]|\b(?:if|while|for|switch|else|return)\b", before) or any(found[1] not in NOT_CALLS for found in CALL.finditer(before)):
        return None
    close = re.compile(r"[()]").search(text, call.end())
    if close is None or close[0] != ")":
        return None
    arguments = [argument.strip() for argument in text[call.end():close.start()].split(",")] if text[call.end():close.start()].strip() else []
    split = [split_parameter(parameter) for parameter in parameters]
    if len(arguments) != passed or arguments != [entry[1] for entry in split[:passed]] or any(not entry[1] for entry in split):
        return None
    if any(re.search(r"\b%s\s*=[^=]" % entry[1], before) for entry in split):
        return None
    added = []
    for index, kind in enumerate(missing, passed):
        if index < len(split):
            if host_type(parameters[index]) is None:
                return None
            added.append(split[index])
        else:
            added.append((kind, "hostArgument%d" % index))
    edits = [(call.end(), close.start(), ", ".join(arguments + [entry[1] for entry in added]))]
    # an object the function names `s32` and hands on as the pointer it is: 64 bits wide on a host
    addresses = {split[index][1] for index, kind in enumerate(wanted[:len(split)]) if kind == "void *" and split[index][0] in ("s32", "int", "u32")}
    added = [("sptr" if argument in addresses else kind, argument) for kind, argument in added]
    if len(wanted) > len(split) or addresses:
        if not c_name or count > 1 or name in source.declared or name in header_names:
            return None
        widened = ["sptr " + split[index][1] if split[index][1] in addresses else parameter for index, parameter in enumerate(parameters)]
        widened += ["%s%s%s" % (kind, "" if kind.endswith("*") else " ", argument) for kind, argument in added if argument.startswith("hostArgument")]
        edits.append((match.start("parameters"), match.end("parameters"), ", ".join(widened)))
    return edits, [entry[0] for entry in added]


def header_function_names(headers):
    """The names the shared headers declare: their declarations are not this pass's to change."""
    return {match["name"] for text in headers for match in SIGNATURE.finditer(text)}


def complete_tree(texts, headers, rounds=6):
    """({relative path: text} of the sources that changed, calls completed). `texts` is {relative path: text}, `headers` the shared headers' texts."""
    header_names = header_function_names(headers)
    changed, total = {}, 0
    current = dict(texts)
    sources = {relative: Source(text, relative.endswith(".c")) for relative, text in current.items()}
    for _ in range(rounds):
        known = definitions(sources)
        progress = 0
        for relative, text in current.items():
            if not any((callee_of(name, known) or ()) and len(entries[0][1] or ()) < len(callee_of(name, known))
                       for name, entries in sources[relative].declared.items()):
                continue
            edited, count = complete_source(text, relative.endswith(".c"), known, header_names)
            if count:
                progress += count
                current[relative] = changed[relative] = edited
                sources[relative] = Source(edited, relative.endswith(".c"))
        total += progress
        if progress == 0:
            break
    return changed, total

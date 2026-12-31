# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure how far the staged Sly 2 code is from linking, and say what is missing.

    python3 port/tools/link_report.py --source DIR --out DIR [--json] [--tsv FILE] [--stubs FILE]
    python3 port/tools/link_report.py --source DIR --staged STAGED_DIR ...

It stages sly2-decomp (port/tools/stage_sly2.py: the plain C and the helper users, the data files, the rewrites),
compiles every staged unit to an x86-64 object, reads each object's symbols with nm, and counts the symbols a link would
need that nothing defines. That is the distance to a link-closed build, the number to drive down. Each missing symbol is
classified with what sly2-decomp itself records, so the number says what to do about it:

    host services           defined by the port's host headers (port/sly2/host): not missing
    libc, C++ runtime       left to the C library and the compiler's runtime
    linkage mismatch        called as C++ and defined as C, or the reverse: a declaration without `extern "C"`
    data                    a global (D_, B_, RO_, g_ and an address) defined in no staged file
    blocker                 a function that stays assembly for good (config/us/blockers.tsv): a host version is needed
    in a unit that failed   a matched function in a staged file that did not compile
    in a file left out      a matched function in a file staging left out
    no matched C yet        a function the decompilation has not matched (its progress report)
    unnamed, unknown        a function that no list holds (func_XXXXXXXX and others)

--aliases writes a C file that settles the linkage mismatches: tail jumps between the names clang gives C++ functions
and the retail names, made only where there is one candidate (overloads are left, since a guess would call the wrong
function). --stubs writes a C file with a trap for every missing function, so a link closes and the first call of a function without
host code stops the run with its name (sly2_host_trap, port/sly2/host/trap.cpp). Linkage mismatches and data get none: they
are bugs to fix, not code to fake. --placeholders adds zero-filled arrays for the missing data, which closes a link and
means nothing else.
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import console_float  # noqa: E402
import object_cache  # noqa: E402
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

TARGET = None  # the machine's own: a cross compile has no C library headers to include
# an address-named datum, or a global the decompilation has named (its convention: g_ and then a camel-case name)
DATA_SYMBOL = re.compile(r"^(?:(?:D|B|RO|SD)_(?:(?:FLT|STR)_)?[0-9A-Fa-f]{6}|g_[A-Za-z0-9])")
IDENTIFIER = re.compile(r"^[A-Za-z_]\w*$")
LIBC = frozenset("""
    bzero memcpy memset memmove memcmp memchr strlen strcpy strncpy strcat strncat strcmp strncmp strchr strrchr strstr strtok
    sprintf snprintf vsprintf printf puts putchar abs labs exit abort atoi atol rand srand qsort bsearch malloc calloc realloc free
    sqrt sqrtf sin sinf cos cosf tan tanf atan atanf atan2 atan2f asin asinf acos acosf exp expf log logf log10 pow powf
    fabs fabsf floor floorf ceil ceilf fmod fmodf toupper tolower isdigit isalpha isspace
    __divdi3 __udivdi3 __moddi3 __umoddi3 __stack_chk_fail __stack_chk_guard __chkstk_darwin __chkstk
""".split())

CATEGORY_RUNTIME = "C++ runtime"
CATEGORY_HOST = "host services"
CATEGORY_LIBC = "libc"
CATEGORY_MISMATCH = "linkage mismatch"
CATEGORY_DATA = "data"
CATEGORY_BLOCKER = "blocker"
CATEGORY_FAILED_UNIT = "in a unit that failed"
CATEGORY_LEFT_OUT = "in a file left out"
CATEGORY_UNMATCHED = "no matched C yet"
CATEGORY_UNKNOWN = "unnamed, unknown"
RESOLVED = (CATEGORY_HOST, CATEGORY_LIBC, CATEGORY_RUNTIME)
RUNTIME = re.compile(r"^(?:__cxa_|_Unwind_|__gxx_|_ZSt|_ZNSt|_Znw|_Zna|_Zdl|_Zda|__dso_handle|__cxx)")
# a file that calls a function another file defines declares it under the function's name and the address of that call's file
# (`EndDmaCnt__4DMAS_157348`): the decompilation's own link resolves it by address, a host link by the name without it
ADDRESS_SUFFIX = re.compile(r"^(?P<base>[A-Za-z_]\w*?)_[0-9A-F]{6}$")
# a free function named the gcc 2.95 way, its name then `__F` and its argument types (`InitCritSect__FP8CRITSECT`): what a caller declares
# as C where the definition is C++ (clang's name for it) or C (the plain name)
GCC2_FUNCTION = re.compile(r"^(?P<base>[A-Za-z_]\w*?)__F[A-Za-z0-9_]+$")
GCC2_METHOD = re.compile(r"^(?P<method>[A-Za-z_]\w*?)__(?P<length>\d+)(?P<rest>.*)$")
VTABLE_SYMBOL = re.compile(r"^_ZT[VIS]")
VTABLE_SLOTS = 48  # virtual functions a placeholder vtable has room for
FAKEABLE = (CATEGORY_BLOCKER, CATEGORY_FAILED_UNIT, CATEGORY_LEFT_OUT, CATEGORY_UNMATCHED, CATEGORY_UNKNOWN)


def nm_executable():
    for name in (os.environ.get("NM"), "llvm-nm", "/opt/homebrew/opt/llvm/bin/llvm-nm", "nm"):
        if name and shutil.which(name):
            return shutil.which(name)
    raise SystemExit("error: needs llvm-nm (or an nm that reads ELF) on PATH or in $NM")


def gcc2_methods(defined):
    """{(method, class): [defined symbols]}: names in the style the retail symbol table has for C++ methods (Decref__4CRef).
    Overloads share a key, which is why the value is a list."""
    methods = collections.defaultdict(list)
    for symbol in sorted(defined):
        # a C function named that way is `Decref__4CRef`; one a C++ unit defines without extern "C" is `_Z15Decref__4CRefP4CRef`
        match = GCC2_METHOD.match(mangled_base(symbol) or symbol)
        if match:
            length = int(match.group("length"))
            methods[(match.group("method"), match.group("rest")[:length])].append(symbol)
    return methods


def cxx_members(defined):
    """{(class, method): [defined symbols]} of the members clang names the Itanium way (`_ZN4GIFS11AddPrimPackEiim`). A caller that
    uses the retail symbol's gcc 2.95 name (`AddPrimPack__4GIFSiiUl`) as a C function needs an alias to one of these."""
    members = collections.defaultdict(list)
    for symbol in sorted(defined):
        parts = nested_name(symbol)
        if parts is not None:
            members[(parts[-2], parts[-1])].append(symbol)
    return members


CALLSITE_PREFIX = re.compile(r"^c[0-9A-F]{6}(?P<rest>__.+)$")  # `c21EBB8__5OSTRMi`: a constructor name behind the address of its caller's file
GCC2_CONSTRUCTOR = re.compile(r"^(?:c[0-9A-F]{6})?__(?P<length>\d+)(?P<rest>[A-Za-z_].*)$")
GCC2_TO_ITANIUM = {"i": "i", "l": "l", "s": "s", "c": "c", "f": "f", "d": "d", "v": "v", "b": "b", "x": "x", "Ui": "j", "Ul": "m", "Us": "t",
                   "Uc": "h", "Ux": "y"}


def gcc2_arguments_as_itanium(text):
    """gcc 2.95's argument types of a function name (`Pvi` pointer to void, int) in the Itanium ABI's letters, or None when the text uses a
    type this does not know (a class, a function pointer)."""
    result, position = "", 0
    while position < len(text):
        if text[position] in "PR":
            result += text[position]
            position += 1
            continue
        if text[position] == "C":  # const
            result += "K"
            position += 1
            continue
        for length in (2, 1):
            code = text[position:position + length]
            if code in GCC2_TO_ITANIUM:
                result += GCC2_TO_ITANIUM[code]
                position += length
                break
        else:
            digits = re.match(r"\d+", text[position:])
            if digits is None:
                return None
            end = position + len(digits.group()) + int(digits.group())
            result += text[position:end]  # a class name is spelled the same way
            position = end
    return result


def constructor_definition(symbol, defined):
    """The one clang-named constructor a retail constructor name stands for (`__5OSTRMi`, or its caller's `c21EBB8__5OSTRMi`: the class OSTRM,
    one int argument), else None."""
    match = GCC2_CONSTRUCTOR.match(symbol)
    if match is None:
        return None
    length = int(match.group("length"))
    rest = match.group("rest")
    class_name, arguments = rest[:length], gcc2_arguments_as_itanium(rest[length:])
    if arguments is None or len(class_name) != length:
        return None
    name = "_ZN%d%sC1E%s" % (length, class_name, arguments or "v")
    return name if name in defined else None


def gcc2_member_definitions(symbol, members):
    """The clang-named members a gcc 2.95 method name (`AddPrimPack__4GIFSiiUl`) stands for, else None."""
    match = GCC2_METHOD.match(symbol)
    if match is None or not members:
        return None
    length = int(match.group("length"))
    return members.get((match.group("rest")[:length], match.group("method"))) or None


def nested_name(symbol):
    """[component, ...] of a nested Itanium name (`_ZN4CRef6DecrefEv` is [CRef, Decref]), else None."""
    if not symbol.startswith("_ZN"):
        return None
    position, parts = 3, []
    while position < len(symbol) and symbol[position].isdigit():
        end = position
        while symbol[end].isdigit():
            end += 1
        length = int(symbol[position:end])
        parts.append(symbol[end:end + length])
        position = end + length
    return parts if len(parts) >= 2 else None


def mangled_base(symbol):
    """The function name inside a plain Itanium-mangled symbol (`_Z6McOpenFileiv` is OpenMemoryCardFile), else None."""
    match = re.match(r"^_Z(\d+)", symbol)
    if not match:
        return None
    length = int(match.group(1))
    start = match.end()
    name = symbol[start:start + length]
    return name if len(name) == length else None


def parse_nm(output):
    """(defined, undefined) symbol sets from `nm -g` output; weak undefined symbols are not required."""
    defined, undefined = set(), set()
    for line in output.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "U":
            undefined.add(parts[1])
        elif len(parts) == 3 and parts[1] not in ("U", "w", "v"):
            defined.add(parts[2])
    return defined, undefined


def compile_unit(clang, staged, out, unit, target):
    """(unit, object path or None, first error)."""
    relative = unit.relative_to(staged / "src")
    obj = out / (relative.as_posix().replace("/", "__") + ".o")
    language = ["-x", "c", "-std=gnu89"] if unit.suffix == ".c" else ["-x", "c++", "-std=gnu++98"]
    # The console has no read-only memory: the game writes to tables its symbols call rodata (SetRgba stores into a static bitmap's colours),
    # so the data files that define them are compiled as writable data.
    language += WRITABLE_RODATA if relative.parts[0] == "rodata" else []
    result = object_cache.run(
        [clang] + (["--target=" + target] if target else []) + ["-c", "-O0", "-w", "-ferror-limit=0", "-fno-exceptions",
         "-fno-rtti", "-fno-stack-protector", "-D_FORTIFY_SOURCE=0", *FLOATING_POINT, *SANITIZE, "-I", str(staged / "include"), "-I", str(staged / "src")] + language
        + (["-finstrument-functions"] if os.environ.get("SLY2_TRACE_CALLS") else []) + [str(unit), "-o", str(obj)],
        unit, obj, console_float.compile_unit, console_float.IDENTITY)
    if result.returncode:
        errors = re.findall(r"error: (.*)", result.stderr)
        return relative.as_posix(), None, errors[0] if errors else result.stderr.strip()[:200]
    return relative.as_posix(), obj, ""


def symbols_of(output, strip_underscore):
    defined, undefined = parse_nm(output)
    if strip_underscore:  # Mach-O puts an underscore before every C symbol
        defined = {symbol[1:] if symbol.startswith("_") else symbol for symbol in defined}
        undefined = {symbol[1:] if symbol.startswith("_") else symbol for symbol in undefined}
    return defined, undefined


def read_symbols(nm, obj, strip_underscore):
    output = subprocess.run([nm, "--no-demangle", "-g", str(obj)], capture_output=True, text=True).stdout
    return symbols_of(output, strip_underscore)


OBJECTS_PER_NM = 100  # starting the program costs more than reading an object


def read_symbols_of_all(nm, objects, strip_underscore):
    """read_symbols of each object, in their order, with one nm for many objects: it heads each one's symbols with `path:`."""
    objects = [str(obj) for obj in objects]
    groups = [objects[start:start + OBJECTS_PER_NM] for start in range(0, len(objects), OBJECTS_PER_NM)]

    def read_group(group):
        if len(group) == 1:
            return [read_symbols(nm, group[0], strip_underscore)]
        output = subprocess.run([nm, "--no-demangle", "-g", *group], capture_output=True, text=True).stdout
        headings, texts = {path + ":" for path in group}, {}
        lines = []  # what comes before the first heading: nothing
        for line in output.splitlines():
            if line in headings:
                lines = texts.setdefault(line[:-1], [])
            else:
                lines.append(line)
        return [symbols_of("\n".join(texts[path]), strip_underscore) if path in texts else read_symbols(nm, path, strip_underscore) for path in group]

    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        return [symbols for group in pool.map(read_group, groups) for symbols in group]


def load_metadata(source):
    """What sly2-decomp records about its functions: matched name -> file, blocker name -> kind, unmatched names."""
    metadata = {"matched": {}, "blockers": {}, "unmatched": set(), "address": {}, "renamed": {}}
    manifest = source / sly2.MANIFEST
    if manifest.is_file():
        rows = sly2.read_tsv(manifest)
        metadata["matched"] = {row["name"]: row["file"] for row in rows}
        # a function the records name one way and its source defines under the old name (ResetSlotheap, defined as func_0011CDB8)
        metadata["renamed"] = {row["name"]: row["symbol"] for row in rows if row.get("symbol") and row["symbol"] != row["name"]}
        metadata["address"] = {row["name"]: row["address"].upper().replace("0X", "").zfill(6) for row in rows if row.get("address")}
    blockers = source / sly2.BLOCKERS
    if blockers.is_file():
        metadata["blockers"] = {row["name"]: row["kind"] for row in sly2.read_tsv(blockers)}
    report = source / "progress" / "us" / "report.json"
    if report.is_file():
        with open(report, encoding="utf-8") as handle:
            data = json.load(handle)
        for unit in data.get("units", []):
            for function in unit.get("functions", []):
                if function.get("fuzzy_match_percent", 0) < 100:
                    metadata["unmatched"].add(function["name"])
    return metadata


def suffix_target(base, defined, mangled_defined):
    """The one definition of the function an address-suffixed name stands for, or None."""
    if base in defined:
        return base
    found = mangled_defined.get(base)
    return found[0] if found and len(found) == 1 else None


def named_definition(name, defined, mangled_defined):
    """The one definition of the function a name stands for: the name itself, or without the address of the caller's file, or without the
    `__F` and argument types of gcc 2.95's naming (`PvAllocSwClearImpl__Fi_1AE4F8` is `PvAllocSwClearImpl`); None when there is not exactly one."""
    candidates = [name]
    prefixed = CALLSITE_PREFIX.match(name)
    if prefixed is not None:
        candidates.append(prefixed.group("rest"))
    suffixed = ADDRESS_SUFFIX.match(name)
    if suffixed is not None:
        candidates.append(suffixed.group("base"))
    for candidate in list(candidates):
        gcc2 = GCC2_FUNCTION.match(candidate)
        if gcc2 is not None:
            candidates.append(gcc2.group("base"))
    for candidate in candidates:
        found = suffix_target(candidate, defined, mangled_defined)
        if found is not None:
            return found
    return None


WRITABLE_RODATA = ["-Dconst="]
# The console rounds every product before it adds. Clang's default on arm64 fuses the two, and `a * a - b * b` of two equal numbers is
# then the rounding error of one product instead of 0: the culling divided by it and gave the world an opacity of -36 million.
FLOATING_POINT = ["-ffp-contract=off"]
# SLY2_SANITIZE=1: the compiler checks every access to memory (AddressSanitizer), with the game's heap marked by heap.cpp. Globals are left out: the
# game reads across the ends of neighbours. Run with ASAN_OPTIONS=halt_on_error=0:handle_segv=0 to get every fault of a run.
SANITIZE = (["-fsanitize=address", "-fsanitize-recover=address", "-gline-tables-only", "-mllvm", "-asan-globals=0"]
            if os.environ.get("SLY2_SANITIZE") else [])
READ_ONLY_DATA_SYMBOL = re.compile(r"^RO_(?P<address>[0-9A-Fa-f]{6,8})$")
DATA_DEFINITION = re.compile(r"^[A-Za-z]+_(?P<address>[0-9A-Fa-f]{6,8})$")


def same_address_data(symbol, defined):
    """The one definition of read-only data at the retail address `symbol` names, under another prefix, else None. The code calls a table
    `RO_002A3868` where the data file defines it as `D_002A3868`: one object at retail, and a zero-filled stand-in on a host when the link
    does not see it. Read-only names only: a name for a variable the game writes must not alias a const definition."""
    named = READ_ONLY_DATA_SYMBOL.match(symbol)
    if named is None:
        return None
    address = int(named.group("address"), 16)
    found = [name for name in defined if name != symbol and (match := DATA_DEFINITION.match(name)) is not None
             and int(match.group("address"), 16) == address]
    return found[0] if len(found) == 1 else None


GENERATED_TABLE = "g_offsets_"  # stage_sly2's tables of option offsets, named after a class whose name may end with an address


def address_definition(symbol, defined, address):
    """The one definition named with the retail address of `symbol` (`GTrunc_11D7F0` for GTrunc__Ff at 0x11D7F0), else None. It tells
    apart overloads that the names alone cannot (GTrunc of a float and of a double)."""
    if not address or symbol not in address:
        return None
    suffix = "_" + address[symbol]
    found = [name for name in defined if not name.startswith(GENERATED_TABLE)
             and ((name if ADDRESS_SUFFIX.match(name) else mangled_base(name)) or "").endswith(suffix)]
    return found[0] if len(found) == 1 else None


def suffixed_definition(symbol, defined, mangled_defined=None):
    """The one definition that is `symbol` with a gcc 2.95 argument suffix (`RunNextBootQueueEntry` called, `RunNextBootQueueEntry__FP5BOOTQ`
    defined, as C or as a C++ function of that name), or None when there is none or more than one (overloads)."""
    found = [name for name in defined if name.startswith(symbol + "__F")]
    for base, names in (mangled_defined or {}).items():
        if base.startswith(symbol + "__F"):
            found.extend(names)
    return found[0] if len(found) == 1 else None


def address_named_definition(symbol, defined, mangled_defined, address):
    """The one definition named for the retail address of `symbol` (`func_0010C8C8` for RefCallAddStgSwitchStage at 0x10C8C8): the records
    give a function its name, and a source that was not renamed still defines it under the address name."""
    if not address or symbol not in address:
        return None
    return named_definition("func_%08X" % int(address[symbol], 16), defined, mangled_defined)


def alias_target(symbol, defined, mangled_defined, methods, members=None, address=None, renamed=None):
    """The one symbol a linkage mismatch should be an alias of, or None when it is ambiguous or not a mismatch.

    A call as C++ of a function defined as C aliases to that C name; a call as C of a function defined as C++ aliases to the
    one mangled definition; a method called by clang's name aliases to its gcc2-style definition. More than one candidate
    (overloads) is ambiguous: no alias is made, since guessing would call the wrong function."""
    exact = address_definition(symbol, defined, address)
    if exact is not None:
        return exact
    if renamed and symbol in renamed:
        found = named_definition(renamed[symbol], defined, mangled_defined)
        if found is not None:
            return found
    found = address_named_definition(symbol, defined, mangled_defined, address)
    if found is not None:
        return found
    constructor = constructor_definition(symbol, defined)
    if constructor is not None:
        return constructor
    parts = nested_name(symbol)
    if parts is not None:
        found = methods.get((parts[-1], parts[-2])) if methods else None
        return found[0] if found and len(found) == 1 else None
    found = gcc2_member_definitions(symbol, members)
    if found is not None:
        return found[0] if len(found) == 1 else None
    if (ADDRESS_SUFFIX.match(symbol) is not None or GCC2_FUNCTION.match(symbol) is not None
            or CALLSITE_PREFIX.match(symbol) is not None):
        found = named_definition(symbol, defined, mangled_defined)
        if found is not None:
            return found
    base = mangled_base(symbol)
    if base is not None:
        found = named_definition(base, defined, mangled_defined)
        if found is not None:
            return found
        found = suffixed_definition(base, defined, mangled_defined)
        if found is not None:
            return found
        return base if base in LIBC else None  # memset declared as C++ (`_Z6memsetPvij`) is the C library's
    found = mangled_defined.get(symbol)
    if found:
        return found[0] if len(found) == 1 else None
    return suffixed_definition(symbol, defined, mangled_defined)


def classify(symbol, defined, mangled_defined, host_names, metadata, failed_files, left_out_files, methods=None, members=None):
    """The category of a symbol nothing defines, and a detail."""
    if symbol in host_names:
        return CATEGORY_HOST, ""
    if symbol in LIBC:
        return CATEGORY_LIBC, ""
    if RUNTIME.match(symbol):
        return CATEGORY_RUNTIME, ""
    parts = nested_name(symbol)
    if parts is not None and methods is not None:
        found = methods.get((parts[-1], parts[-2]))
        if found:
            return CATEGORY_MISMATCH, "called as a C++ method, defined as " + (found[0] if len(found) == 1 else "%d overloads" % len(found))
    renamed = metadata.get("renamed", {}).get(symbol)
    if renamed is not None:
        found = named_definition(renamed, defined, mangled_defined)
        if found is not None:
            return CATEGORY_MISMATCH, "recorded under another name, defined as " + found
    found = address_named_definition(symbol, defined, mangled_defined, metadata.get("address"))
    if found is not None:
        return CATEGORY_MISMATCH, "recorded by name, its source defines it under its address name as " + found
    constructor = constructor_definition(symbol, defined)
    if constructor is not None:
        return CATEGORY_MISMATCH, "a constructor called by its gcc 2.95 name, defined as " + constructor
    found = gcc2_member_definitions(symbol, members)
    if found is not None:
        return CATEGORY_MISMATCH, "called as a C function by its gcc 2.95 method name, defined as C++ member " + (
            found[0] if len(found) == 1 else "%d overloads" % len(found))
    if (ADDRESS_SUFFIX.match(symbol) is not None or GCC2_FUNCTION.match(symbol) is not None
            or CALLSITE_PREFIX.match(symbol) is not None):
        found = named_definition(symbol, defined, mangled_defined)
        if found is not None:
            return CATEGORY_MISMATCH, "named with its caller's file or the gcc 2.95 way, defined as " + found
    base = mangled_base(symbol)
    if base is not None:
        found = named_definition(base, defined, mangled_defined)
        if found is not None:
            return CATEGORY_MISMATCH, "called as C++, defined as " + found
        found = suffixed_definition(base, defined, mangled_defined)
        if found is not None:
            return CATEGORY_MISMATCH, "called as C++, defined with a gcc 2.95 argument suffix as " + found
        if base in host_names:
            return CATEGORY_HOST, ""
        if base in LIBC:
            return CATEGORY_MISMATCH, "declared as C++ (no extern \"C\"), the C library's " + base
        symbol = base
    elif symbol in mangled_defined:
        found = mangled_defined[symbol]
        return CATEGORY_MISMATCH, "called as C, defined as C++: " + (found[0] if len(found) == 1 else "%d overloads" % len(found))
    elif suffixed_definition(symbol, defined, mangled_defined) is not None:
        return CATEGORY_MISMATCH, "called by its retail name, defined with a gcc 2.95 argument suffix as " + suffixed_definition(symbol, defined, mangled_defined)
    if DATA_SYMBOL.match(symbol):
        return CATEGORY_DATA, ""
    if symbol in metadata["blockers"]:
        return CATEGORY_BLOCKER, metadata["blockers"][symbol]
    file = metadata["matched"].get(symbol)
    if file is not None:
        if file in failed_files:
            return CATEGORY_FAILED_UNIT, file
        if file in left_out_files:
            return CATEGORY_LEFT_OUT, file
    if symbol in metadata["unmatched"]:
        return CATEGORY_UNMATCHED, ""
    return CATEGORY_UNKNOWN, ""


def analyse(source, staged, out, left_out_files, target=TARGET):
    clang = stage_sly2.width_debt.clang_executable()
    nm = nm_executable()
    out.mkdir(parents=True, exist_ok=True)
    units = sorted(path for path in (staged / "src").rglob("*") if path.suffix in (".c", ".cpp"))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        compiled = list(pool.map(lambda unit: compile_unit(clang, staged, out, unit, target), units))
    failed = {relative: error for relative, obj, error in compiled if obj is None}
    objects = [obj for _, obj, _ in compiled if obj is not None]
    defined, referenced_by = set(), collections.defaultdict(int)
    undefined = set()
    for object_defined, object_undefined in read_symbols_of_all(nm, objects, target is None and sys.platform == "darwin"):
        defined |= object_defined
        undefined |= object_undefined
        for symbol in object_undefined:
            referenced_by[symbol] += 1
    mangled_defined = collections.defaultdict(list)
    for symbol in sorted(defined):
        base = mangled_base(symbol)
        if base is not None:
            mangled_defined[base].append(symbol)
    host_names = sly2.host_service_names()
    methods = gcc2_methods(defined)
    members = cxx_members(defined)
    metadata = load_metadata(source)
    missing = []
    for symbol in sorted(undefined - defined):
        category, detail = classify(symbol, defined, mangled_defined, host_names, metadata, set(failed), left_out_files, methods, members)
        row = {"symbol": symbol, "category": category, "detail": detail, "units": referenced_by[symbol], "alias": ""}
        if category == CATEGORY_MISMATCH:
            row["alias"] = alias_target(symbol, defined, mangled_defined, methods, members, metadata["address"], metadata.get("renamed")) or ""
        if category == CATEGORY_DATA:
            row["data_alias"] = same_address_data(symbol, defined) or ""
        missing.append(row)
    return {"units": len(units), "objects": len(objects), "failed": failed, "defined": len(defined), "missing": missing}


def summarise(result, top):
    counts = collections.Counter(row["category"] for row in result["missing"])
    needing = [row for row in result["missing"] if row["category"] not in RESOLVED]
    mismatches = [row for row in result["missing"] if row["category"] == CATEGORY_MISMATCH]
    by_category = {}
    for category in [CATEGORY_MISMATCH, CATEGORY_DATA, CATEGORY_BLOCKER, CATEGORY_FAILED_UNIT, CATEGORY_LEFT_OUT,
                     CATEGORY_UNMATCHED, CATEGORY_UNKNOWN, CATEGORY_HOST, CATEGORY_LIBC, CATEGORY_RUNTIME]:
        rows = sorted((row for row in result["missing"] if row["category"] == category),
                      key=lambda row: (-row["units"], row["symbol"]))
        by_category[category] = {"symbols": counts[category], "most_referenced": rows[:top]}
    return {
        "units": result["units"],
        "objects": result["objects"],
        "units_failed": len(result["failed"]),
        "defined_symbols": result["defined"],
        "undefined_symbols": len(result["missing"]),
        "still_missing": len(needing),
        "aliasable": sum(1 for row in mismatches if row["alias"]),
        "ambiguous_mismatches": sum(1 for row in mismatches if not row["alias"]),
        "still_missing_with_aliases": len(needing) - sum(1 for row in mismatches if row["alias"]),
        "categories": by_category,
        "failures": collections.Counter(re.sub(r"'[^']*'", "'X'", error) for error in result["failed"].values()).most_common(8),
    }


ALIAS_HEADER = r"""/* Generated by port/tools/link_report.py: aliases between the names clang gives C++ functions and the names the retail
   symbol table gives them. Each is a tail jump to the real function: the two names have the same calling convention, so the
   arguments and the result pass straight through. */
#if defined(__APPLE__)
#define SLY2_LABEL(name) "_" name
#define SLY2_FUNCTION_TYPE(name) ""
#else
#define SLY2_LABEL(name) name
#define SLY2_FUNCTION_TYPE(name) ".type " name ",@function\n"
#endif
#if defined(__x86_64__) || defined(__i386__)
#define SLY2_JUMP "jmp "
#elif defined(__aarch64__)
#define SLY2_JUMP "b "
#else
#error "no tail jump for this architecture"
#endif
#define SLY2_ALIAS(alias, target) \
    __asm__(".text\n.globl " SLY2_LABEL(alias) "\n" SLY2_FUNCTION_TYPE(alias) SLY2_LABEL(alias) ":\n" SLY2_JUMP SLY2_LABEL(target))
"""


def write_aliases(path, result):
    """Writes the alias file; returns the number of aliases."""
    rows = [row for row in result["missing"] if row["category"] == CATEGORY_MISMATCH and row["alias"]
            and IDENTIFIER.match(row["symbol"]) and IDENTIFIER.match(row["alias"])]
    lines = [ALIAS_HEADER]
    for row in rows:
        lines.append('SLY2_ALIAS("%s", "%s");' % (row["symbol"], row["alias"]))
    Path(path).write_text("\n".join(lines) + "\n")
    return len(rows)


def write_stubs(path, result, placeholders):
    lines = ["/* Generated by port/tools/link_report.py: traps for functions the port has no code for. */",
             "extern void sly2_host_trap(const char *name);", ""]
    # a vtable or type information (`_ZTV4GIFS`) is data the compiler lays out, not a function to trap: a host file defines the virtual that emits it
    functions = [row["symbol"] for row in result["missing"] if row["category"] in FAKEABLE and IDENTIFIER.match(row["symbol"])
                 and not VTABLE_SYMBOL.match(row["symbol"])]
    for symbol in functions:
        lines.append('void %s(void) { sly2_host_trap("%s"); }' % (symbol, symbol))
    data = []
    if placeholders:
        lines += ["", "/* Zero-filled stand-ins for data the decompilation has not defined in C: they close a link and are not the game's data. */"]
        data = [row["symbol"] for row in result["missing"] if row["category"] == CATEGORY_DATA and IDENTIFIER.match(row["symbol"])]
        for symbol in data:
            lines.append("unsigned char %s[0x1000] __attribute__((aligned(16)));" % symbol)
    if placeholders:
        vtables = [row["symbol"] for row in result["missing"] if row["symbol"].startswith("_ZTV") and IDENTIFIER.match(row["symbol"])]
        if vtables:
            lines += ["", "/* Vtables the decompilation lays out as data of its own and nothing defines for a host's compiler (a class without an",
                      "   out-of-line first virtual): offset, type information, then slots that trap by class on the first virtual call. */"]
        for symbol in vtables:
            lines.append("static void trap_%s(void) { sly2_host_trap(\"a virtual function of %s\"); }" % (symbol, symbol[4:]))
            lines.append("void *%s[%d] = {0, 0, %s};" % (symbol, VTABLE_SLOTS + 2, ", ".join(["(void *)trap_" + symbol] * VTABLE_SLOTS)))
    Path(path).write_text("\n".join(lines) + "\n")
    return len(functions), len(data)


def write_tsv(path, result):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write("symbol\tcategory\tdetail\tunits\talias\n")
        for row in result["missing"]:
            handle.write("%s\t%s\t%s\t%d\t%s\n" % (row["symbol"], row["category"], row["detail"], row["units"], row["alias"]))


def print_report(summary):
    print("%d units staged, %d compiled to objects, %d failed" % (summary["units"], summary["objects"], summary["units_failed"]))
    for message, count in summary["failures"]:
        print("  %4d  %s" % (count, message[:100]))
    print("%d symbols defined; %d referenced and defined nowhere, %d of them still missing" % (
        summary["defined_symbols"], summary["undefined_symbols"], summary["still_missing"]))
    print("%d linkage mismatches have one unambiguous alias, %d are ambiguous; with the aliases %d would still be missing" % (
        summary["aliasable"], summary["ambiguous_mismatches"], summary["still_missing_with_aliases"]))
    for category, data in summary["categories"].items():
        if data["symbols"]:
            print("  %6d  %s" % (data["symbols"], category))
            for row in data["most_referenced"][:4]:
                print("          %-44s %4d units %s" % (row["symbol"], row["units"], row["detail"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", help="sly2-decomp checkout (or %s)" % sly2.SOURCE_ENVIRONMENT)
    parser.add_argument("--out", required=True, type=Path, help="where the staged tree and the objects go")
    parser.add_argument("--staged", type=Path, help="an existing staged/ directory, instead of staging again")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    parser.add_argument("--tsv", type=Path, help="write every missing symbol with its category here")
    parser.add_argument("--stubs", type=Path, help="write a C file of traps for the missing functions")
    parser.add_argument("--aliases", type=Path, help="write a C file of aliases that settle the linkage mismatches")
    parser.add_argument("--placeholders", action="store_true", help="with --stubs, add zero-filled arrays for missing data")
    parser.add_argument("--top", type=int, default=8, help="symbols to list per category (default 8)")
    parser.add_argument("--target", default=TARGET, help="a clang target; the default is the machine's own")
    args = parser.parse_args(argv)

    source = Path(args.source or os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser().resolve()
    out = args.out.expanduser().resolve()
    left_out = set()
    if args.staged:
        staged = args.staged.expanduser().resolve()
    else:
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST), sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        report = stage_sly2.stage(source, out, classified)
        staged = Path(report["staged_root"])
        left_out = set(report["left_out"])
    result = analyse(source, staged, out / "objects", left_out, args.target)
    summary = summarise(result, args.top)
    if args.tsv:
        write_tsv(args.tsv, result)
    if args.aliases:
        summary["aliases_written"] = write_aliases(args.aliases, result)
    if args.stubs:
        functions, data = write_stubs(args.stubs, result, args.placeholders)
        summary["stubs"] = {"functions": functions, "data_placeholders": data}
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print_report(summary)
        if args.aliases:
            print("wrote %d aliases to %s" % (summary["aliases_written"], args.aliases))
        if args.stubs:
            print("wrote %d traps and %d data placeholders to %s" % (summary["stubs"]["functions"], summary["stubs"]["data_placeholders"], args.stubs))
    return 0


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The host build of the staged Sly 2 game: stages sly2-decomp, compiles its units for the host, links them with the host services
(port/sly2/host), the renderer and a program, and closes the link with traps and placeholders (port/tools/link_report.py).

Used by build_sly2.py (the native program) and by the tests that run the game's own code (tests/sly2_window_build.py adds their
programs). It needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp), clang and SDL3 (pkg-config).
"""

import bisect
import concurrent.futures
import functools
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
HOST = ROOT / "port" / "sly2" / "host"
RUNTIME = ROOT / "port" / "runtime"
sys.path.insert(0, str(ROOT / "port" / "tools"))

import disc_data  # noqa: E402
import link_report  # noqa: E402
import console_float  # noqa: E402
import object_cache  # noqa: E402
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

UNITS = ["dmas/StartupDma_file.cpp", "sdk/sceDmaGetChan.cpp", "sdk/_SendDmaChain.cpp", "sdk/fun_002413e0.cpp", "sdk/fun_00241368.c",
         "sdk/StopDmaChannel.c"]

RENDERER_SOURCES = [
    "renderer/direct.cpp", "renderer/gl.cpp", "renderer/texture.cpp", "renderer/texture_pack.cpp", "renderer/texture_pool.cpp",
    "renderer/shader.cpp", "renderer/gl_warmup.cpp", "renderer/program_cache.cpp", "renderer/render_opt.cpp", "renderer/framebuffer.cpp",
    "common/env.cpp", "common/log.cpp", "common/stats.cpp", "common/parallel.cpp", "common/json.cpp", "common/breadcrumbs.cpp",
    "common/cache_folder.cpp", "common/crash.cpp", "common/crash_symbols.cpp", "common/process.cpp", "common/system_info.cpp",
    "common/profiler.cpp", "common/perf_capture.cpp", "common/precise_wait.cpp", "common/sampler.cpp", "common/slow_cpu.cpp",
    "common/zip_writer.cpp", "common/ps2_float.cpp", "sly1/build_info.cpp", "platform/window.cpp", "platform/gpu_driver.cpp",
]

def sdl3_flags():
    """(compile flags, link flags) of SDL3 from pkg-config, or None."""
    if not shutil.which("pkg-config"):
        return None
    compile_flags = subprocess.run(["pkg-config", "--cflags", "sdl3"], capture_output=True, text=True)
    link_flags = subprocess.run(["pkg-config", "--libs", "sdl3"], capture_output=True, text=True)
    if compile_flags.returncode or link_flags.returncode:
        return None
    return compile_flags.stdout.split(), link_flags.stdout.split()


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


def available():
    return bool(source_checkout() and shutil.which("clang++") and shutil.which("clang") and sdl3_flags())


COMPILE_HOST = ("clang++", "-std=c++20", "-w", *link_report.FLOATING_POINT, *link_report.SANITIZE)
TABLES = ("DMACHANNEL *g_apdmachanRegisters[",)  # the DMA channels' register blocks, as staging wrote it into the SDK's data file
HOST_MODULES = (("mmio", HOST), ("dmas_virtual", HOST), ("kernel", HOST), ("dma_address", HOST), ("vif1", HOST), ("vu1", HOST), ("trap", HOST),
                ("gs_bridge", HOST), ("display_window", HOST), ("software_gs", HOST), ("texture_check", HOST), ("gpu_gs", HOST), ("gs_thread", HOST), ("macos_app", HOST), ("gs_stream", RUNTIME))


# The game's draw environments are not separate objects: retail's data places them inside the double buffer's record (g_dbuff,
# sceGsSetDefDBuff's DBuff: two display environments, then each draw environment behind its GIF tag), under names of their own. The
# decompilation does not define that data yet, so a test whose link closes with placeholders puts those names at their offsets in it.
GS_DATA_ALIASES = r"""
extern "C" { alignas(16) unsigned char g_dbuff[0x1000]; }   // the double buffer's record (the program defines it for the aliases)
#if defined(__APPLE__)
#define SLY2_SYMBOL(name) "_" #name
#else
#define SLY2_SYMBOL(name) #name
#endif
#define SLY2_DATA_ALIAS(name, target, offset) \
    __asm__(".globl " SLY2_SYMBOL(name) "\n.set " SLY2_SYMBOL(name) ", " SLY2_SYMBOL(target) "+" #offset)
SLY2_DATA_ALIAS(D_002DEB80, g_dbuff, 0);      // the record itself, as the pause menu's picture options name it
SLY2_DATA_ALIAS(B_002DEBD0, g_dbuff, 0x50);   // the first draw environment's GIF tag
SLY2_DATA_ALIAS(B_002DEBE0, g_dbuff, 0x60);   // and the environment itself
SLY2_DATA_ALIAS(B_002DEBF0, g_dbuff, 0x70);   // its second register, the depth buffer
SLY2_DATA_ALIAS(B_002DECC0, g_dbuff, 0x140);  // the second's GIF tag
SLY2_DATA_ALIAS(g_2decd0, g_dbuff, 0x150);    // and the environment
SLY2_DATA_ALIAS(g_2dece0, g_dbuff, 0x160);    // its depth buffer
"""
GS_DATA_ALIAS_NAMES = {"g_dbuff", "D_002DEB80", "B_002DEBD0", "B_002DEBE0", "B_002DEBF0", "B_002DECC0", "g_2decd0", "g_2dece0"}

HEAP_DEFINES = {"g_2f6380", "g_2f6384", "g_2f6388", "B_002F638C", "g_2f639c", "g_critsectBackMemory", "g_apbBackMemoryMark"} | GS_DATA_ALIAS_NAMES  # heap.cpp; the aliases


def table_unit(staged, prefixes):
    """A unit of just the staged data lines that start with one of `prefixes` (the tables the units under test read)."""
    lines = []
    for prefix in prefixes:
        found = None
        for path in sorted((staged / "src" / "data").glob("*.cpp")):
            for line in path.read_text().splitlines():
                if line.startswith(prefix):
                    found = line
                    break
            if found:
                break
        if found is None:
            return None
        lines.append(found)
    return '#include "types.h"\n#include "dmachannel.h"\n#include "sly2_host_mmio.h"\n' + "\n".join(lines) + "\n"


def whole_requested(units):
    return isinstance(units, str) and units == "all"


def staged_unit(obj, build, staged):
    """The staged source file an object of build/objects was compiled from, and its name relative to the objects directory."""
    relative = Path(obj).relative_to(build / "objects").with_suffix("")  # sdk__file.cpp.o -> the staged unit
    return staged_units(staged)[relative.as_posix()], relative


@functools.lru_cache(maxsize=None)
def staged_units(staged):
    """{name of the object without its suffix: staged source file}."""
    return {path.relative_to(staged / "src").as_posix().replace("/", "__"): path
            for path in (staged / "src").rglob("*") if path.suffix in (".c", ".cpp")}


def defined_names(objects):
    """The names each object defines, in the order of `objects`."""
    return [defined for defined, _ in link_report.read_symbols_of_all(link_report.nm_executable(), objects, sys.platform == "darwin")]


RENAMED = {}  # {object: the names its last compile renamed}: a unit renamed for one reason keeps those names when renamed for another


def compile_renamed(obj, requested, build, staged):
    """Compile the unit of `obj` again with each of `names` renamed (-D name=name_<unit>), as static would have done.
    Returns the compiler's error text, or None when the object was rewritten."""
    clang = stage_sly2.width_debt.clang_executable()
    unit, relative = staged_unit(obj, build, staged)
    flags = []
    names = RENAMED.setdefault(str(obj), {})
    names.update(dict.fromkeys(requested))
    for name in names:
        base = link_report.mangled_base(name) or name
        flags += ["-D%s=%s_%s" % (base, base, relative.as_posix().replace(".", "_").replace("-", "_"))]
        print("renaming %s in %s\n" % (base, relative), end="")  # one write: the units are compiled in parallel
    language = ["-x", "c", "-std=gnu89"] if unit.suffix == ".c" else ["-x", "c++", "-std=gnu++98"]
    language += link_report.WRITABLE_RODATA if relative.parts[0] == "rodata" else []
    done = object_cache.run([clang, "-c", "-O0", "-w", "-fno-exceptions", "-fno-rtti", "-fno-stack-protector", "-D_FORTIFY_SOURCE=0",
                             *link_report.FLOATING_POINT, *link_report.SANITIZE,
                             "-I", str(staged / "include"), "-I", str(staged / "src"), *flags,
                             *(["-finstrument-functions"] if os.environ.get("SLY2_TRACE_CALLS") else []), *language, str(unit), "-o", obj],
                            unit, obj, console_float.compile_unit, console_float.IDENTITY)
    return None if done.returncode == 0 else done.stderr[:1500]


def without_host_replaced(objects, build, staged, host_defined=frozenset()):
    """The objects of the game's own SDK units that the host replaces (the pad, memory card and CD libraries answer by port/sly2/host):
    an object that defines only names the host defines is left out of the link. A unit that also defines other functions (the matched
    file of a class whose one method the host rewrites) is compiled again with the host-defined names renamed, so the rest of it links."""
    host_names = sly2.host_service_names() | set(host_defined)  # the headers' calls and whatever the host modules define

    def keep(obj, defined):
        """Whether the object stays in the link (rewritten without the names the host defines, when it has others)."""
        replaced = sorted(name for name in defined if name in host_names or link_report.mangled_base(name) in host_names)
        if not replaced:
            return True
        kept = len(replaced) < len(defined) and compile_renamed(obj, replaced, build, staged) is None
        print("host replaces %s of %s, the rest is kept\n" % (", ".join(replaced[:3]), Path(obj).name) if kept
              else "host replaces %s (%s)\n" % (Path(obj).name, ", ".join(replaced[:3])), end="")
        return kept

    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        verdicts = list(pool.map(keep, objects, defined_names(objects)))
    return [obj for obj, kept in zip(objects, verdicts) if kept]


def rename_duplicates(objects, build, staged):
    """The decompilation has unit-local helpers that are not static and share a name (a function `T` in three units): the host's
    linker refuses two definitions. Each later unit that defines a name already defined is compiled again with the name renamed
    (-D name=name_<unit>), which is what static would have done."""
    seen = set()
    clashing = []
    for obj, defined in zip(objects, defined_names(objects)):
        clashes = sorted(name for name in defined if name in seen and not name.startswith("_ZT") and not name.startswith("_ZN"))
        seen |= defined
        if clashes:
            clashing.append((obj, clashes))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        for error in pool.map(lambda job: compile_renamed(*job, build, staged), clashing):
            assert error is None, error
    return objects


SW_FIELD = re.compile(r"/\* (0x[0-9A-Fa-f]+) \*/ [^;/{}]*?\b(\w+)(?:\[[^\]]*\])?;")


def retail_addresses(source):
    """{name: retail address} of the decompilation's symbol list."""
    text = (source / "config" / "matching" / "symbol_addrs.txt").read_text()
    return {match[1]: int(match[2], 16) for match in re.finditer(r"^(\w+)\s*=\s*0x([0-9A-Fa-f]+)", text, re.MULTILINE)}


def retail_address(name, addresses):
    """The retail address of a global: the symbol list's, or the one its name carries; None when neither tells."""
    written = re.fullmatch(r"(?:B|D|RO)_(?:FLT_|STR_)?([0-9A-F]{6}|[0-9A-F]{8})", name)
    return addresses.get(name, int(written[1], 16) if written else None)


def world_names_by_address(source, names):
    """{name: retail offset into the world} of those `names` whose retail address is the world's or after it: the caller keeps the offsets that
    are members."""
    addresses = retail_addresses(source)
    found = {}
    for name in names:
        address = retail_address(name, addresses)
        if address is not None and address >= addresses["g_sw"]:
            found[name] = address - addresses["g_sw"]
    return found


STAND_IN_SIZE = 0x1000
STAND_IN_LIMIT = 0x100000


def size_stand_ins(stubs_path, addresses):
    """Give each zero-filled stand-in at least twice the room retail has up to its next named global (a host's pointers are twice as wide): the game
    clears and fills these globals whole, and one that is too small loses the globals after it. Returns the names that grew."""
    ordered = sorted(set(addresses.values()))
    grown = []

    def resize(match):
        address = retail_address(match[1], addresses)
        following = bisect.bisect_right(ordered, address) if address is not None else len(ordered)
        if following == len(ordered):
            return match[0]
        size = min(2 * (ordered[following] - address), STAND_IN_LIMIT)
        if size <= STAND_IN_SIZE:
            return match[0]
        grown.append(match[1])
        return "unsigned char %s[0x%X]" % (match[1], size)

    text = Path(stubs_path).read_text()
    Path(stubs_path).write_text(re.sub(r"^unsigned char (\w+)\[0x%X\]" % STAND_IN_SIZE, resize, text, flags=re.MULTILINE))
    return grown


ADDRESS_NAME = re.compile(r"(?:B|D|RO)_[0-9A-Z_]*")


def merge_stand_ins(stubs_path, addresses, defined):
    """The decompilation reads some globals under two names (g_cshd is D_003DCFE8 to FillShaders). Two stand-ins would be two objects, and what one
    file writes the other never sees: takes all but one out of the stubs file. A name in `defined` (what the objects define) is the one kept, then
    a real name before one made from the address. Returns the (name, kept name) pairs, aliases for the link."""
    text = Path(stubs_path).read_text()
    stand_ins = set(re.findall(r"^unsigned char (\w+)\[", text, re.MULTILINE))
    names = {}
    for name in stand_ins | set(defined):
        address = retail_address(name, addresses)
        if address:
            names.setdefault(address, []).append(name)
    pairs = []
    for same in names.values():
        kept = min(same, key=lambda name: (name not in defined, bool(ADDRESS_NAME.fullmatch(name)), name))
        pairs += [(name, kept) for name in same if name != kept and name in stand_ins and name not in defined]
    merged = {name for name, _ in pairs}
    lines = [line for line in text.splitlines() if not ((match := re.match(r"unsigned char (\w+)\[", line)) and match[1] in merged)]
    Path(stubs_path).write_text("\n".join(lines) + "\n")
    return sorted(pairs)


def link_aliases(pairs):
    """The linker's arguments that make each name another name of its target."""
    if sys.platform == "darwin":
        return ["-Wl,-alias,_%s,_%s" % (target, name) for name, target in pairs]
    return ["-Wl,--defsym=%s=%s" % (name, target) for name, target in pairs]


def world_member_aliases(source, staged, build, names=()):
    """The world's globals that retail names by address (g_sw_dlObstacle is the world's obstacle list, config/us/aliased_globals.tsv) as aliases of the host
    world's members: a retail offset into the world is not a host offset (its members are pointer-wide), so each alias is the member that sw.h
    comments at that retail offset, at the offset the host compiler gives it (measured by a probe program). `names` are the globals nothing defines:
    those that lie on a member are its aliases too. Returns the source of a host module."""
    rows = [row for row in sly2.read_tsv(source / "config" / "us" / "aliased_globals.tsv") if row["container"] == "g_sw"]
    members = {}
    text = (staged / "include" / "sw.h").read_text()
    start = text.index("struct SW ")
    for match in SW_FIELD.finditer(text[start:text.index("\n};", start)]):
        members.setdefault(int(match.group(1), 16), match.group(2))
    offsets_by_name = {row["alias"]: int(row["offset"], 16) for row in rows}
    offsets_by_name.update(world_names_by_address(source, [name for name in names if name not in offsets_by_name]))
    wanted = [(name, members[offset]) for name, offset in offsets_by_name.items() if offset in members and offset]
    probe = build / "sw_probe.cpp"
    probe.write_text('#include "sw.h"\n#include <stdio.h>\nint main() {\n' + "".join(
        '    printf("%%s %%ld\\n", "%s", (long)__builtin_offsetof(SW, %s));\n' % (member, member) for _, member in wanted)
        + '    printf("SW_SIZE %ld\\n", (long)sizeof(SW));\n}\n')
    done = subprocess.run(["clang++", "-w", "-std=gnu++98", "-I", str(staged / "include"), "-I", str(staged / "src"), str(probe), "-o", str(build / "sw_probe")],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[:2000]
    offsets = dict(line.split() for line in subprocess.run([str(build / "sw_probe")], capture_output=True, text=True).stdout.splitlines())
    lines = ["// generated by sly2_host_build.world_member_aliases", "#if defined(__APPLE__)", '#define SLY2_LABEL(name) "_" name', "#else",
             "#define SLY2_LABEL(name) name", "#endif"]
    for alias, member in wanted:
        lines.append('__asm__(".globl " SLY2_LABEL("%s") "\\n.set " SLY2_LABEL("%s") ", " SLY2_LABEL("g_sw") "+%s");' % (alias, alias, offsets[member]))
    return "\n".join(lines) + "\n", [(alias, int(offsets[member])) for alias, member in wanted], int(offsets["SW_SIZE"])


def place_world_aliases(stubs_path, pairs, world_size):
    """Mach-O cannot alias a symbol of another object at an offset (`.set` to an undefined symbol stays undefined), so on macOS the world
    and its aliases are defined in one object, the stubs: the world gets the size of SW and each alias that would be a zero stub is an
    offset into it. Returns the names placed."""
    lines = Path(stubs_path).read_text().splitlines()
    if not any(line.startswith("unsigned char g_sw[") for line in lines):
        return []
    placed = []
    kept = []
    names = dict(pairs)
    for line in lines:
        match = re.match(r"unsigned char (\w+)\[", line)
        if match and match.group(1) == "g_sw":
            line = "unsigned char g_sw[0x%X] __attribute__((aligned(16)));" % max(0x1000, world_size)
        elif match and match.group(1) in names:
            placed.append(match.group(1))
            continue
        kept.append(line)
    for name in placed:
        kept.append('__asm__(".globl _%s\\n.set _%s, _g_sw+%d");' % (name, name, names[name]))
    Path(stubs_path).write_text("\n".join(kept) + "\n")
    return placed


# Globals that retail names by address although they lie inside another global object: {object: (header, type, {name: member})}. The code
# uses both names of the same memory, so a placeholder of its own cuts the name off from the object. The menus advanced by a clock
# (0x2DDF10) that stood at 0 beside the game's clock, whose dtReal it is. Offsets are the host compiler's, measured by a probe.
MEMBER_NAMES = {
    "g_2dded0": ("clock.h", "CLOCK", {"g_2dded4": "dt", "B_FLT_002DDEE0": "field_0x10", "B_FLT_002DDEEC": "arate[1]", "g_2ddf10": "dtReal",
                                      "g_2ddf18": "tickStart"}),
    "g_cm": ("cm.h", "CM", {"g_2ddf54": "field_0x14", "g_2ddfa0": "mat", "D_002DE18C": "rgbaFog", "B_002DE220": "field_0x2E0", "B_002DE240": "fCut",
                            "g_pcplcyActive": "acpr[0].pcplcy", "B_002DE2E0": "cpman", "B_002DE390": "cplook", "g_2de3b8": "cplook.field_0x28",
                            "g_k30cam": "k30cam", "g_2de514": "k30cam.field_0xB4"}),
    "g_2dea28": ("vifs.h", "VIFS", {"g_2dea34": "pbCur"}),
    "g_jobmgr": ("jobmgr.h", "JOBMGR", {"B_002DEB40": "oidJob", "B_002DEB44": "oidTask", "B_002DEB48": "oidRestart"}),
    "g_joy": ("joy.h", "JOY", {"B_FLT_002E0C20": "dtIdle", "B_002E0CB4": "grfbtnLatest", "B_002E0CBC": "grfbtnHeld", "B_002E0CCC": "rumble"}),
    "g_save": ("memcard.h", "SAVE", {"B_002F633C": "mc"}),
    "g_pausemenu": ("pausemenu.h", "PAUSEMENU", {"B_003DA0B8": "state"}),
    "g_hudlabel": ("hudlabel.h", "HUDLABEL", {"B_003DA0D8": "label"}),
    "g_sndsystem": ("sndsystem.h", "SNDSYSTEM", {"B_003DD050": "field_0x10", "g_dlAmbActive": "dl", "B_003DD0E4": "field_0xA4",
                                                 "g_uEffectsVolumeOption": "grid[1][0]", "g_uMusicVolumeOption": "grid[1][1]"}),
    "g_subtitle": ("subtitle.h", "SUBTITLE", {"B_004435F4": "color", "B_004435F8": "grf"}),
}


def member_offsets(staged, build, names):
    """({object: its host size}, {name: its host offset in the object}) of MEMBER_NAMES' objects in `names`. One probe a header: they clash."""
    def probe(container):
        header, structure, members = MEMBER_NAMES[container]
        source = build / ("probe_%s.cpp" % container)
        source.write_text('#include "%s"\n#include <stdio.h>\nint main() {\n    printf("size %%ld\\n", (long)sizeof(%s));\n' % (header, structure)
                          + "".join('    printf("%s %%ld\\n", (long)__builtin_offsetof(%s, %s));\n' % (name, structure, member)
                                    for name, member in members.items()) + "}\n")
        done = subprocess.run(["clang++", "-w", "-std=gnu++98", "-I", str(staged / "include"), "-I", str(staged / "src"), str(source), "-c", "-o",
                               str(source.with_suffix(".o"))], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:2000]
        done = subprocess.run(["clang++", "-Wl,-undefined,dynamic_lookup" if sys.platform == "darwin" else "-Wl,--unresolved-symbols=ignore-all",
                               str(source.with_suffix(".o")), "-o", str(source.with_suffix(""))], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:2000]
        done = subprocess.run([str(source.with_suffix(""))], capture_output=True, text=True)
        return container, {name: int(offset) for name, offset in (line.split() for line in done.stdout.splitlines())}

    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        measured = dict(pool.map(probe, [container for container in MEMBER_NAMES if container in names]))
    sizes = {container: offsets.pop("size") for container, offsets in measured.items()}
    return sizes, measured


def place_member_names(stubs_path, staged, build):
    """Make the placeholders MEMBER_NAMES lists names of their place in their object, when the object is a placeholder too (an alias at an
    offset has to be defined with its object). Returns the names placed."""
    lines = Path(stubs_path).read_text().splitlines()
    stand_ins = {match[1]: index for index, line in enumerate(lines) if (match := re.match(r"unsigned char (\w+)\[", line))}
    sizes, offsets = member_offsets(staged, build, stand_ins)
    label = "_" if sys.platform == "darwin" else ""
    placed = []
    for container, size in sizes.items():
        declared = int(re.search(r"\[(\w+)\]", lines[stand_ins[container]])[1], 0)
        if declared < size:
            lines[stand_ins[container]] = "unsigned char %s[0x%X] __attribute__((aligned(16)));" % (container, size)
        for name, offset in offsets[container].items():
            if name in stand_ins:
                lines[stand_ins[name]] = '__asm__(".globl %s%s\\n.set %s%s, %s%s+%d");' % (label, name, label, name, label, container, offset)
                placed.append(name)
    Path(stubs_path).write_text("\n".join(lines) + "\n")
    return placed


def unit_errors(clang, staged, unit, messages=None):
    """The offsets in a staged unit of the compile errors it holds itself, and whether it compiles at all. `messages` gets the error lines."""
    language = ["-x", "c", "-std=gnu89"] if unit.suffix == ".c" else ["-x", "c++", "-std=gnu++98"]
    done = object_cache.run([clang, "-fsyntax-only", "-w", "-ferror-limit=0", "-fno-exceptions", "-fno-rtti", "-D_FORTIFY_SOURCE=0",
                             "-I", str(staged / "include"), "-I", str(staged / "src"), *language, str(unit)], unit)
    if not done.returncode:
        return [], True
    if messages is not None:
        messages.extend(re.findall("^%s:\\d+:\\d+: (?:fatal )?error: .*" % re.escape(str(unit)), done.stderr, re.MULTILINE))
    starts = [0] + [match.end() for match in re.finditer("\n", unit.read_text())]
    return [starts[int(line) - 1] + int(column) - 1
            for line, column in re.findall("^%s:(\\d+):(\\d+): (?:fatal )?error:" % re.escape(str(unit)), done.stderr, re.MULTILINE)], False


def leave_out_failing_functions(staged, unit, messages=None):
    """The number of functions of a staged unit that a host compiler refuses (a pointer cut to 32 bits, a microprogram) and that were made
    declarations, so the unit's other functions and its globals still build. A unit that fails outside its functions is left as it was."""
    clang = stage_sly2.width_debt.clang_executable()
    original = unit.read_text()
    total = 0
    for _ in range(5):
        offsets, compiles = unit_errors(clang, staged, unit, messages)
        if compiles:
            return total
        text, count = stage_sly2.without_functions_at(unit.read_text(), offsets)
        if not count:
            break
        unit.write_text(text)
        total += count
    unit.write_text(original)
    return 0


def build_program(program_source, build, executable, units=UNITS, tables=TABLES, host_modules=HOST_MODULES, stubs=False,
                  defined_by_program=(), aliases=(), allow_failed=False, data_aliases=()):
    """Stage the decompilation, build `units` of the game, the host, the renderer and `program_source`; returns the binary.

    units: a list of paths under the staged src/, or "all" for every staged unit. allow_failed: units that do not compile on the host
    are left out and their functions become traps (the whole game has some), where a short list of units must all compile.
    aliases: (retail name, defined name) pairs the link report cannot find (a definition named differently from the retail symbol).
    data_aliases: (suffixed name, base name) pairs of data; each is aliased only when the link needs the name (the base then gets
    the placeholder, so every reader of the object sees one object, as at retail).
    stubs: close the link with traps for the functions nothing defines and zero-filled data (link_report's stubs and placeholders),
    except the names in `defined_by_program` and the host's own (sly2_host_*)."""
    build = Path(build)
    units_requested = units
    source = source_checkout().resolve()
    classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST),
                                         sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                         sly2.read_tsv(source / sly2.BLOCKERS))
    staged = Path(stage_sly2.stage(source, build / "stage", classified)["staged_root"])
    mini = build / "mini"
    (mini / "src" / "data").mkdir(parents=True)
    os.symlink(staged / "include", mini / "include")
    if not whole_requested(units):
        table = table_unit(staged, tables)
        assert table is not None, "staging did not write the tables the units need"
        (mini / "src" / "data" / "tables.cpp").write_text(table)
    if units == "all":  # every staged unit, the data files too (they define the tables the code reads: no stand-in table unit then)
        units = sorted(str(path.relative_to(staged / "src")) for path in (staged / "src").rglob("*") if path.suffix in (".c", ".cpp"))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        messages = {unit: [] for unit in units}
        left_out = dict(zip(units, pool.map(lambda unit: leave_out_failing_functions(staged, staged / "src" / unit, messages[unit]), units)))
    (build / "left_out_functions.txt").write_text("".join("%s: %d\n%s" % (unit, count, "".join("    %s\n" % line.split("error: ", 1)[1] for line in messages[unit][:4]))
                                                        for unit, count in sorted(left_out.items()) if count))
    for unit, count in sorted(left_out.items()):
        if count:
            print("functions that do not compile left out: %d of %s" % (count, unit))
    for unit in units:
        (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(staged / "src" / unit, mini / "src" / unit)
    empty = build / "empty"
    (empty / "src").mkdir(parents=True)
    result = link_report.analyse(source, mini, build / "objects", set())  # the checkout's own records name the overloads by address
    assert allow_failed or not result["failed"], result["failed"]
    for unit, error in sorted(result["failed"].items()):
        print("unit left out, it does not compile: %s: %s" % (unit, error))
    # a global's suffixed copy is data: the report's aliases are jumps, which would make the object's address the address of code
    data_names = {name for name, _ in data_aliases}
    link_report.write_aliases(str(build / "aliases.c"), {**result, "missing": [row for row in result["missing"] if row["symbol"] not in data_names]})
    settled = (build / "aliases.c").read_text()  # a name the link report aliased itself (its function now builds) is not aliased twice
    still_missing = {row["symbol"] for row in result["missing"]}  # a name the decompilation now defines under the name callers use needs no alias
    aliases = tuple((name, target) for name, target in aliases if 'SLY2_ALIAS("%s"' % name not in settled
                    # a matched C++ unit the host replaces is left out of the link later, so the report does not list its name yet
                    and (name in still_missing or link_report.mangled_base(name) == target))
    with open(build / "aliases.c", "a") as handle:
        for name, target in aliases:
            handle.write('SLY2_ALIAS("%s", "%s");\n' % (name, target))
    data_aliases = tuple(data_aliases) + tuple((row["symbol"], row["data_alias"]) for row in result["missing"] if row.get("data_alias"))
    needed = {row["symbol"] for row in result["missing"]}
    already = (build / "aliases.c").read_text()  # a mismatch the link report settled itself is not aliased twice
    data_aliases = tuple((name, target) for name, target in data_aliases if name in needed and 'SLY2_ALIAS("%s"' % name not in already)
    with open(build / "aliases.c", "a") as handle:
        for name, target in data_aliases:
            handle.write('__asm__(".globl " SLY2_LABEL("%s") "\\n.set " SLY2_LABEL("%s") ", " SLY2_LABEL("%s"));\n' % (name, name, target))
    aliases = tuple(aliases) + data_aliases
    result["missing"] = [row for row in result["missing"] if row["symbol"] not in {name for name, _ in aliases}]
    shaders = build / "shaders"
    shaders.mkdir()
    sw_source, sw_pairs, sw_size = world_member_aliases(source, staged, build, sorted(still_missing))
    # on macOS the aliases go into stubs.c (place_world_aliases): an empty module here
    (build / "sw_aliases.cpp").write_text(sw_source if sys.platform != "darwin" else "// the world's aliases are defined in stubs.c on macOS\n")
    host_modules = tuple(host_modules) + (("sw_aliases", build),)
    done = subprocess.run([sys.executable, str(ROOT / "port" / "tools" / "embed_renderer_shaders.py"), "--out", str(shaders),
                           *(str(ROOT / "port" / "renderer" / "shaders" / name)
                             for name in ("direct.vert", "direct.frag", "upscaled_texture_colours.glsl"))],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    (build / "program.cpp").write_text(program_source)
    include = ["-I", str(staged / "include"), "-I", str(HOST), "-I", str(HOST / "include"), "-I", str(RUNTIME / "include"),
               "-I", str(ROOT / "port" / "common"), "-I", str(ROOT / "port"), "-I", str(shaders), *sdl3_flags()[0]]
    jobs = [[*COMPILE_HOST, "-O1", "-c", *include, str(build / "program.cpp"), "-o", str(build / "program.o")],
            [*COMPILE_HOST, "-O1", "-c", *include, str(shaders / "renderer_shaders.cpp"), "-o", str(build / "shaders.o")]]
    names = ["aliases.o", "program.o", "shaders.o"]
    for name, path in host_modules:
        # Unoptimized, the first ones do not keep up with the frames. The others are optimized too: of a template that several files use
        # the linker keeps one copy, which can be the slowest.
        optimize = "-O2" if name in ("vif1", "vu1", "vu1_translated", "software_gs", "texture_check", "gpu_gs", "gs_bridge", "gs_stream", "gs_thread", "sound_mixer") else "-O1"
        jobs.append([*COMPILE_HOST, optimize, "-c", *include, str(path / (name + ".cpp")), "-o", str(build / (name + ".o"))])
        names.append(name + ".o")
    for source_file in RENDERER_SOURCES:
        out = source_file.replace("/", "_") + ".o"
        jobs.append([*COMPILE_HOST, "-O1", "-c", *include, str(ROOT / "port" / source_file), "-o", str(build / out)])
        names.append(out)
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        for done in pool.map(lambda job: subprocess.run(job, capture_output=True, text=True), jobs):
            assert done.returncode == 0, done.stderr[:2000]
    # what the host modules and the program define (a vtable, a member that emits it) is neither stubbed nor aliased
    nm = link_report.nm_executable()
    host_defined = set(defined_by_program)
    for name in ["program.o"] + [module + ".o" for module, _ in host_modules]:
        defined, _ = link_report.read_symbols(nm, str(build / name), False)
        host_defined |= defined
    host_defined |= {name[1:] for name in host_defined if name.startswith("_")}
    kept = [line for line in (build / "aliases.c").read_text().splitlines()
            if not (line.startswith("SLY2_ALIAS(") and line.split('"')[1] in host_defined)]
    (build / "aliases.c").write_text("\n".join(kept) + "\n")
    done = subprocess.run(["clang", "-c", "-w", "-x", "c", str(build / "aliases.c"), "-o", str(build / "aliases.o")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[:2000]
    merged = []
    if stubs:
        result["missing"] = [row for row in result["missing"]
                             if not row["symbol"].startswith(("sly2_host_", "__asan_")) and row["symbol"] not in host_defined]
        link_report.write_stubs(str(build / "stubs.c"), result, placeholders=True)
        stubbed = {row["symbol"] for row in result["missing"]}
        with open(build / "stubs.c", "a") as handle:  # the base of a data alias that no source needs by itself: weak, so a definition wins
            for target in sorted({target for _, target in data_aliases} - stubbed):
                handle.write("unsigned char %s[0x1000] __attribute__((weak, aligned(16)));\n" % target)
        addresses = retail_addresses(source)
        object_names = set().union(*defined_names(sorted(str(path) for path in (build / "objects").rglob("*.o"))))
        aliased = {name for name, _ in aliases}  # defined in aliases.c already
        merged = [pair for pair in merge_stand_ins(build / "stubs.c", addresses, object_names) if pair[0] not in aliased]
        size_stand_ins(build / "stubs.c", addresses)
        if sys.platform == "darwin":
            place_world_aliases(build / "stubs.c", sw_pairs, sw_size)
        place_member_names(build / "stubs.c", staged, build)
        if ("disc_data", HOST) in host_modules:
            texts = [path.read_text(errors="replace") for path in staged.rglob("*") if path.suffix in (".c", ".cpp", ".h")]
            disc_data.write_table(build / "stubs.c", texts, lambda name: retail_address(name, addresses), addresses.values())
        done = subprocess.run(["clang", "-c", "-w", "-fno-common", "-I", str(HOST), "-x", "c", str(build / "stubs.c"), "-o", str(build / "stubs.o")], capture_output=True, text=True)  # no common symbols: an alias cannot name one
        assert done.returncode == 0, done.stderr[:2000]
        names.append("stubs.o")
    objects = sorted(str(path) for path in (build / "objects").rglob("*.o"))
    if whole_requested(units_requested):
        objects = without_host_replaced(objects, build, staged, host_defined)
        objects = rename_duplicates(objects, build, staged)
    binary = build / executable
    done = subprocess.run(["clang++", *link_report.SANITIZE[:1], *link_aliases(merged), *objects, *(str(build / name) for name in names), *sdl3_flags()[1], "-o", str(binary)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[:3000]
    return binary


def make_build_directory():
    return Path(tempfile.mkdtemp())

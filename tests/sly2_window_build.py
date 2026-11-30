# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds a test program that runs the game's own DMA code, the host's GIF channel and a hidden window with the direct renderer.

Shared by the checks that draw: the game's DMAS builds a chain, the host device walks it, the port's GS front end decodes the
packets and the direct renderer draws them into an OpenGL frame that the program reads back. It needs a sly2-decomp checkout
(OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp), clang and SDL3 (pkg-config).
"""

import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
RUNTIME = ROOT / "port" / "runtime"
sys.path.insert(0, str(ROOT / "port" / "tools"))

import link_report  # noqa: E402
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

UNITS = ["dmas/StartupDma_file.cpp", "sdk/sceDmaGetChan.cpp", "sdk/fun_00241728.cpp", "sdk/fun_002413e0.cpp", "sdk/fun_00241368.c",
         "sdk/fun_00241830.c"]

RENDERER_SOURCES = [
    "renderer/direct.cpp", "renderer/gl.cpp", "renderer/texture.cpp", "renderer/texture_pack.cpp", "renderer/texture_pool.cpp",
    "renderer/shader.cpp", "renderer/gl_warmup.cpp", "renderer/program_cache.cpp", "renderer/render_opt.cpp", "renderer/framebuffer.cpp",
    "common/env.cpp", "common/log.cpp", "common/stats.cpp", "common/parallel.cpp", "common/json.cpp", "common/breadcrumbs.cpp",
    "common/cache_folder.cpp", "common/crash.cpp", "common/crash_symbols.cpp", "common/process.cpp", "common/system_info.cpp",
    "common/profiler.cpp", "common/perf_capture.cpp", "common/precise_wait.cpp", "common/sampler.cpp", "common/slow_cpu.cpp",
    "common/zip_writer.cpp", "common/ps2_float.cpp", "sly1/build_info.cpp", "platform/window.cpp", "platform/gpu_driver.cpp",
]

# What the program needs that the decompilation does not carry yet or another subsystem provides, and the GIF packet helpers.
PROGRAM_PRELUDE = r"""
#include <new>
#include "dmas.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <chrono>
#include <cstdlib>
#include <string>
#include <thread>
#include <vector>
#include "dma_address.h"
#include "gs_bridge.h"
#include "mmio.h"
#include "openrac/native_gs.h"
#include "display_window.h"
#include "renderer/renderer.h"

extern "C" {
char D_002CE488[64];
int g_2de59c, g_2de598, g_2de594, g_2de5a0, B_002DE590;
void func_00236960(const char *) {}
void *PvAllocCopyImpl(void *, int, void *, int) { return nullptr; }
void *CreateSlotheapSwAlign(void *, int, int, int) { return nullptr; }
char g_2dd590[64];
int B_002DD2E0, B_002DD2E4, B_002DD2E8, B_002DD2EC, B_002DD2F0, B_002DD2F4;
int B_004520A8, B_004520D0, B_004520F8, B_00452120, B_00452148, B_00452170;
void CopyAqw__FPvT0i_157660(void *destination, void *source, int quadwords) { memcpy(destination, source, quadwords * 16); }
int sceDmaReset(int) { return 0; }
int sceGsResetPath() { return 0; }
void *sceDmaGetChan(unsigned index);
}
void *PvAllocStackImpl__Fi(void *, int) { return nullptr; }
extern "C" {
void AllocStatic__4DMASiP2QW(void *, int, void *);
void AddDmaCnt__4DMAS(void *);
void AddDmaBulk__4DMASiP2QW(void *, int, void *);
void AddDmaEnd__4DMAS(void *);
void Detach__4DMASPiPP2QW(void *, unsigned *, void **);
void func_00241728(void *channel, void *tag);
}

// the Sly 1 hooks the texture pool offers (live image records) and the adapter sdl_renderer.cpp gives for a multisampled target:
// stand-ins that say there is nothing
extern "C" void sly1_native_trace_texture_lookup(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) {}
struct NativeSlyTextureRecords;
extern "C" int sly1_native_get_texture_records(uint32_t, uint32_t, uint32_t, NativeSlyTextureRecords *) { return 0; }
namespace openrac::renderer { unsigned readable(const RenderTarget &target) { return target.framebuffer; } }

// a GIF packet in the packed A+D format: a tag, then one data and one register address per quadword
static void Packet(std::vector<uint64_t> &out, const std::vector<std::pair<uint64_t, uint64_t>> &writes) {
    out.push_back(writes.size() | (1ull << 15) | (1ull << 60));  // NLOOP, EOP, FLG 0 (packed), NREG 1
    out.push_back(0xE);                                           // register A+D
    for (auto &write : writes) { out.push_back(write.first); out.push_back(write.second); }
}

// z is the depth the chip keeps (24 bits, bigger is nearer)
static uint64_t Xyz(int x, int y, uint32_t z = 0x800000) { return uint64_t(x) | (uint64_t(y) << 16) | (uint64_t(z) << 32); }
"""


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


TABLES = ("DMACHANNEL *D_002C6710[",)  # the DMA channels' register blocks, as staging wrote it into the SDK's data file
HOST_MODULES = (("mmio", HOST), ("dmas_virtual", HOST), ("kernel", HOST), ("dma_address", HOST), ("trap", HOST),
                ("gs_bridge", HOST), ("display_window", HOST), ("macos_app", HOST), ("gs_stream", RUNTIME))


GS_STARTUP_MODULES = HOST_MODULES + tuple((name, HOST) for name in ("heap", "gs_services", "sdk_services", "varargs", "display_driver", "gifs_virtual", "ps2_float_c"))

# What the game's own StartupGs needs to run (tests/test_sly2_startup_gs.py), and the game's frame loop on top of it
GS_STARTUP_UNITS = UNITS + [
    "gs/BlendDisplayOnBufferMismatch_file.cpp", "sdk/sceGsResetGraph.c", "sdk/fun_002405f0.c", "sdk/sceGsSetDefDBuff.c",
    "sdk/sceGszbufaddr.c", "sdk/sceGsSetDefDrawEnv.c", "sdk/sceGsSetDefClear.c", "sdk/sceGsSetDefDispEnv.cpp",
    "sdk/sceGsPutDispEnv.cpp", "sdk/sceGsPutDrawEnv.cpp", "sdk/sceGsSetHalfOffset.c", "sdk/sceGsSwapDBuff.cpp",
    "rwm/NewSema_file.cpp", "gifs/__4GIFS_file.cpp", "vifs/__4VIFS_file.cpp", "sdk/fun_00236960.cpp", "sdk/sceDmaReset.cpp",
    "sdk/fun_002417f0.cpp", "sdk/memclr.cpp", "sdk/sceDmaPutEnv.cpp",
]
# The game's draw environments are not separate objects: retail's data places them inside the double buffer's record (B_002DEB80,
# sceGsSetDefDBuff's DBuff: two display environments, then each draw environment behind its GIF tag), under names of their own. The
# decompilation does not define that data yet, so a test whose link closes with placeholders puts those names at their offsets in it.
GS_DATA_ALIASES = r"""
extern "C" { alignas(16) unsigned char B_002DEB80[0x1000]; }   // the double buffer's record (the program defines it for the aliases)
#if defined(__APPLE__)
#define SLY2_SYMBOL(name) "_" #name
#else
#define SLY2_SYMBOL(name) #name
#endif
#define SLY2_DATA_ALIAS(name, target, offset) \
    __asm__(".globl " SLY2_SYMBOL(name) "\n.set " SLY2_SYMBOL(name) ", " SLY2_SYMBOL(target) "+" #offset)
SLY2_DATA_ALIAS(B_002DEBD0, B_002DEB80, 0x50);   // the first draw environment's GIF tag
SLY2_DATA_ALIAS(B_002DEBE0, B_002DEB80, 0x60);   // and the environment itself
SLY2_DATA_ALIAS(B_002DECC0, B_002DEB80, 0x140);  // the second's GIF tag
SLY2_DATA_ALIAS(g_2decd0, B_002DEB80, 0x150);    // and the environment
"""
GS_DATA_ALIAS_NAMES = {"B_002DEB80", "B_002DEBD0", "B_002DEBE0", "B_002DECC0", "g_2decd0"}

GS_STARTUP_TABLES = TABLES + ("unsigned int D_002C66F0[8]",)  # the GS mode state sceGsResetGraph fills, as staged
HEAP_DEFINES = {"g_2f6380", "g_2f6384", "g_2f6388", "B_002F638C", "g_2f639c", "B_002F6390", "B_002F63A0"} | GS_DATA_ALIAS_NAMES  # heap.cpp; the aliases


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


def without_host_replaced(objects, build):
    """The objects of the game's own SDK units that the host replaces (the pad, memory card and CD libraries answer by port/sly2/host):
    an object that defines a name the host defines is left out of the link."""
    nm = link_report.nm_executable()
    host_names = sly2.host_service_names()
    kept = []
    for obj in objects:
        defined, _ = link_report.read_symbols(nm, obj, sys.platform == "darwin")
        replaced = sorted(name for name in defined if name in host_names)
        if replaced:
            print("host replaces %s (%s)" % (Path(obj).name, ", ".join(replaced[:3])))
        else:
            kept.append(obj)
    return kept


def rename_duplicates(objects, build, staged):
    """The decompilation has unit-local helpers that are not static and share a name (a function `T` in three units): the host's
    linker refuses two definitions. Each later unit that defines a name already defined is compiled again with the name renamed
    (-D name=name_<unit>), which is what static would have done."""
    nm = link_report.nm_executable()
    clang = stage_sly2.width_debt.clang_executable()
    seen = {}
    result = []
    for obj in objects:
        defined, _ = link_report.read_symbols(nm, obj, sys.platform == "darwin")
        clashes = sorted(name for name in defined if name in seen and not name.startswith("_ZT") and not name.startswith("_ZN"))
        for name in defined:
            seen.setdefault(name, obj)
        if not clashes:
            result.append(obj)
            continue
        relative = Path(obj).relative_to(build / "objects").with_suffix("")  # sdk__file.cpp.o -> the staged unit
        unit = next(path for path in (staged / "src").rglob("*") if path.suffix in (".c", ".cpp")
                    and path.relative_to(staged / "src").as_posix().replace("/", "__") == relative.as_posix())
        flags = []
        for name in clashes:
            base = link_report.mangled_base(name) or name
            flags += ["-D%s=%s_%s" % (base, base, relative.as_posix().replace(".", "_").replace("-", "_"))]
            print("renaming %s in %s" % (base, relative))
        language = ["-x", "c", "-std=gnu89"] if unit.suffix == ".c" else ["-x", "c++", "-std=gnu++98"]
        done = subprocess.run([clang, "-c", "-O0", "-w", "-fno-exceptions", "-fno-rtti", "-fno-stack-protector", "-D_FORTIFY_SOURCE=0",
                               "-I", str(staged / "include"), "-I", str(staged / "src"), *flags, *language, str(unit), "-o", obj],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:1500]
        result.append(obj)
    return result


def build_program(program_source, build, executable, units=UNITS, tables=TABLES, host_modules=HOST_MODULES, stubs=False,
                  defined_by_program=(), aliases=(), allow_failed=False):
    """Stage the decompilation, build `units` of the game, the host, the renderer and `program_source`; returns the binary.

    units: a list of paths under the staged src/, or "all" for every staged unit. allow_failed: units that do not compile on the host
    are left out and their functions become traps (the whole game has some), where a short list of units must all compile.
    aliases: (retail name, defined name) pairs the link report cannot find (a definition named differently from the retail symbol).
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
    for unit in units:
        (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(staged / "src" / unit, mini / "src" / unit)
    empty = build / "empty"
    (empty / "src").mkdir(parents=True)
    result = link_report.analyse(source, mini, build / "objects", set())  # the checkout's own records name the overloads by address
    assert allow_failed or not result["failed"], result["failed"]
    link_report.write_aliases(str(build / "aliases.c"), result)
    with open(build / "aliases.c", "a") as handle:
        for name, target in aliases:
            handle.write('SLY2_ALIAS("%s", "%s");\n' % (name, target))
    result["missing"] = [row for row in result["missing"] if row["symbol"] not in {name for name, _ in aliases}]
    shaders = build / "shaders"
    shaders.mkdir()
    done = subprocess.run([sys.executable, str(ROOT / "port" / "tools" / "embed_renderer_shaders.py"), "--out", str(shaders),
                           *(str(ROOT / "port" / "renderer" / "shaders" / name)
                             for name in ("direct.vert", "direct.frag", "upscaled_texture_colours.glsl"))],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    (build / "program.cpp").write_text(program_source)
    include = ["-I", str(staged / "include"), "-I", str(HOST), "-I", str(HOST / "include"), "-I", str(RUNTIME / "include"),
               "-I", str(ROOT / "port" / "common"), "-I", str(ROOT / "port"), "-I", str(shaders), *sdl3_flags()[0]]
    jobs = [["clang++", "-std=c++20", "-w", "-c", *include, str(build / "program.cpp"), "-o", str(build / "program.o")],
            ["clang++", "-std=c++20", "-w", "-c", *include, str(shaders / "renderer_shaders.cpp"), "-o", str(build / "shaders.o")]]
    names = ["aliases.o", "program.o", "shaders.o"]
    for name, path in host_modules:
        jobs.append(["clang++", "-std=c++20", "-w", "-c", *include, str(path / (name + ".cpp")), "-o", str(build / (name + ".o"))])
        names.append(name + ".o")
    for source_file in RENDERER_SOURCES:
        out = source_file.replace("/", "_") + ".o"
        jobs.append(["clang++", "-std=c++20", "-w", "-O1", "-c", *include, str(ROOT / "port" / source_file), "-o", str(build / out)])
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
    if stubs:
        result["missing"] = [row for row in result["missing"]
                             if not row["symbol"].startswith("sly2_host_") and row["symbol"] not in host_defined]
        link_report.write_stubs(str(build / "stubs.c"), result, placeholders=True)
        done = subprocess.run(["clang", "-c", "-w", "-x", "c", str(build / "stubs.c"), "-o", str(build / "stubs.o")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:2000]
        names.append("stubs.o")
    objects = sorted(str(path) for path in (build / "objects").rglob("*.o"))
    if whole_requested(units_requested):
        objects = without_host_replaced(objects, build)
        objects = rename_duplicates(objects, build, staged)
    binary = build / executable
    done = subprocess.run(["clang++", *objects, *(str(build / name) for name in names), *sdl3_flags()[1], "-o", str(binary)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[:3000]
    return binary


def make_build_directory():
    return Path(tempfile.mkdtemp())

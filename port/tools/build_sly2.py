#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the native Sly 2 program: every staged unit of sly2-decomp, the host services (port/sly2/host), the renderer and port/sly2/main.cpp.

    python3 port/tools/build_sly2.py --source <sly2-decomp> --out <absolute build directory>

Writes <out>/sly2. The units that do not compile on the host are left out and the functions nothing defines are traps that name the
function when the game calls one (port/sly2/host/trap.cpp), so the program runs as far as the decompilation lets it and stops there.
Needs clang, clang++ and SDL3 (pkg-config); the retail disc image is only needed to run (`sly2 --disc IMAGE`).
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import sly2_host_build as host_build  # noqa: E402  (the host build: staging, the link report, traps, aliases)

BUILD_MARKER = ".sly2-build"
PROGRAM = ROOT / "port" / "sly2" / "main.cpp"

# Two units declare the SDK's file calls as C++ functions (no extern "C"), so they reach for `sceRead(int, int, int)` and `sceClose(int)`:
# the host's C definitions answer them.
ALIASES = (("_Z7sceReadiii", "sceRead"),
           # the id table lookup at 0x1ED5D0 is defined as ...A_1ed5d0 (the data's second table) and called as ...B_1ed5d0 by the bitmap and palette code
           ("PidFindInIdTableB_1ed5d0", "PidFindInIdTableA_1ed5d0"),
           # PumpFile passes the buffer as the integer it keeps its address in (sptr, a long on a host): same register as the host's pointer
           ("_Z7sceReadili", "sceRead"), ("_Z8sceClosei", "sceClose"),
           # the matrix inversions call FInvertMatrix as a C++ function of two ints and two pointers; the host defines it as C
           ("_Z21FInvertMatrix__FiPfT1iiPvS_", "FInvertMatrix__FiPfT1"),
           # one caller declares the world search with ints for every argument (its pointers are null there); the host defines it as C
           ("_Z24CploFindSwObjectsByClassP2SWiiiii", "CploFindSwObjectsByClass"),
           # SetupDefaultPathzone declares HookupCg as a C++ function; the host's version (vu0_services) is C
           ("_Z8HookupCgP2CG", "HookupCg__FP2CG"),
           # the load request calls the file stream's FOpenLocation as a C function; the decompilation defines it as a method of its own class
           ("CBinaryFileStream_FOpenLocation", "_ZN24CBinaryFileStream_184D6013FOpenLocationEP3Loc"),
           # CloneCloth declares the by-value matrix inverse as a C++ function (no extern "C"); the staging renames it, the host defines it as C.
           ("_Z26InvertMatrix4AffineByValuePK7MATRIX4", "InvertMatrix4AffineByValue"),
           # ConvertXfMatrix4 (the #127 draft) declares the matrix product by value over its own 64-byte type, as a C++ function; the host's is C
           ("_Z19__ml__FRC7MATRIX4T0RK9M4_22FF40S1_", "__ml__FRC7MATRIX4T0"),
           # the SDK math units (asinf and kin) call fabsf by its address name (0x244EF8); libm has it
           ("func_00244EF8", "fabsf"),
           # AddLo calls the root object's activation by a file-local name (a copy of the declaration, 0x1A5478), host code defines it under its address name
           ("func_00148300_1A5478", "func_00148300"),
           # UpdateSnd's file renames the SDK's cycle counter and sound flush, and declares the first with a clock argument the function ignores.
           ("TickReadCount_1FD830", "TickReadCount"), ("snd_FlushSoundCommands_1FD830", "snd_FlushSoundCommands"))

HOST_MODULE_NAMES = ("heap", "gs_services", "sdk_services", "varargs", "display_driver", "gifs_virtual", "ps2_float_c", "cd_services",
                     "memcard_services", "pad_services", "pad_source", "sound_services", "backfills", "constructor_list", "call_trace", "movie_services", "world_services", "camera_services", "window_services", "difficulty_services", "vtable_services", "vu0_services", "stream_services", "sound_members", "option_services", "emitter_members", "segment_services", "glob_services", "geom_services", "so_services")


# the load request's read buffer and the two buffers retail names inside it (stream_services.cpp)
STREAM_DEFINES = ("B_002F7980", "B_00303980", "B_003B3980", "B_003CF980", "B_003DD040", "B_003DD05C", "B_003DD074")


def suffixed_data_aliases():
    """(suffixed name, base name) from the checkout's config/us/suffixed_globals.tsv: one source names a global by a suffixed copy
    (`B_003DD490_154E10`) that retail has as the same object; a host has no definition for it, and a placeholder of its own splits it."""
    path = host_build.source_checkout() / "config" / "us" / "suffixed_globals.tsv"
    if not path.exists():
        return ()
    return tuple((row["alias"], row["base"]) for row in host_build.sly2.read_tsv(path))


def build(out, explored=()):
    """Build into `out` (emptied first: it must be a new directory, an empty one or an earlier build) and return the program's path."""
    out = Path(out)
    if not out.is_absolute():
        sys.exit("the build directory must be an absolute path: %s" % out)
    if out.exists() and (Path.cwd().is_relative_to(out) or (any(out.iterdir()) and not (out / BUILD_MARKER).exists())):
        sys.exit("refusing to empty %s: it is not a previous build of this program" % out)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    (out / BUILD_MARKER).write_text("a build directory of build_sly2.py: it may be emptied by the next build\n")
    modules = (host_build.HOST_MODULES + tuple((name, host_build.HOST) for name in HOST_MODULE_NAMES)
               + (("disc_reader", host_build.RUNTIME), ("pad", ROOT / "port" / "platform")))
    program = host_build.GS_DATA_ALIASES + PROGRAM.read_text() + "".join('extern "C" void %s() {}\n' % name for name in explored)
    return host_build.build_program(program, out, "sly2", units="all", tables=(), host_modules=modules, stubs=True,
                                      defined_by_program=tuple(host_build.HEAP_DEFINES) + STREAM_DEFINES + tuple(explored), allow_failed=True,
                                      aliases=ALIASES, data_aliases=suffixed_data_aliases())


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source", help="the sly2-decomp checkout (default: OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp)")
    parser.add_argument("--out", required=True, help="absolute build directory")
    parser.add_argument("--explore", default="", help="NAME[,NAME]: functions to treat as doing nothing (an experiment, not the game)")
    arguments = parser.parse_args()
    if arguments.source:
        os.environ["OPENTHIEVIUS_SOURCE_SLY2"] = str(Path(arguments.source).resolve())
    if not host_build.available():
        sys.exit("needs a sly2-decomp checkout, clang, clang++ and SDL3 (pkg-config)")
    print(build(arguments.out, tuple(name for name in arguments.explore.split(",") if name)))


if __name__ == "__main__":
    main()

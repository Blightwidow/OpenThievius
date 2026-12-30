#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the native Sly 2 program: every staged unit of sly2-decomp, the host services (port/sly2/host), the renderer and port/sly2/main.cpp.

    python3 port/tools/build_sly2.py --source <sly2-decomp> --out <absolute build directory> [--disc IMAGE]

Writes <out>/sly2. The units that do not compile on the host are left out and the functions nothing defines are traps that name the
function when the game calls one (port/sly2/host/trap.cpp), so the program runs as far as the decompilation lets it and stops there.
Needs clang, clang++ and SDL3 (pkg-config); the retail disc image is needed to run (`sly2 --disc IMAGE`);
given to the build too (--disc or SLY2_DISC), its VU1 microprograms are translated to the host's own instructions, which is faster.
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import sly2_host_build as host_build  # noqa: E402  (the host build: staging, the link report, traps, aliases)
import vu1_programs  # noqa: E402

BUILD_MARKER = ".sly2-build"
PROGRAM = ROOT / "port" / "sly2" / "main.cpp"

# Two units declare the SDK's file calls as C++ functions (no extern "C"), so they reach for `sceRead(int, int, int)` and `sceClose(int)`:
# the host's C definitions answer them.
ALIASES = (("_Z7sceReadiii", "sceRead"),
           # Carry_InitReach (the carry code) calls MeasureCrv as a C++ function; the host defines it as C (so_services.cpp)
           ("_Z10MeasureCrvP3CRV", "MeasureCrv"),
           # the clone of a sidebag binding calls itself for the next one by another name of the same address (config/matching/symbol_addrs.txt)
           ("VarbClone", "func_0012B0E8"),
           # the source file of the cut-camera binding at 0x107888 defines it under another name (RefAddJsgEvent17); the option table uses the manifest's
           ("RefCallCutCamera", "RefAddJsgEvent17"),
           # the streamed glob loader calls the instance loader by a name of its own
           ("func_001699E8_16CAA0", "LoadGlobDuplicatesFromBrx"),
           ("LoadGlobDuplicatesFromBrx_16CAA0", "LoadGlobDuplicatesFromBrx"), ("LoadGlobDuplicatesFromBrx_16A000", "LoadGlobDuplicatesFromBrx"),
           # the shuffle's table loads its record with the function of 0x1EDFA0, which its source names after the action segment's
           ("CloneSaa", "CloneActseg__FP6ACTSEGT0"),
           # names src/MANIFEST.tsv gives a function whose source defines it under another
           ("AddSeqRecordRumble", "AddJsgPadPattern"), ("GetSoPathzone", "func_00259B18"), ("UpdateEffectOwner", "UpdateRipg__FP4RIPG"),
           ("func_00155660", "GoalPostRun_Update"), ("func_00220388", "CarryThrow_AdjustCameraGoal"), ("func_00232520", "snd_SendIOPCommand21"),
           ("func_00233130", "snd_SendIOPCommand68"),
           # calls by the address-style name of a function the decompilation has named since (config/us/calls.tsv, src/MANIFEST.tsv)
           ("func_001E0820", "AddSeqRecordCutCamera"), ("func_001E1540", "AddSeqRecordBinocCut"), ("func_00128CB8", "PpairClone"),
           # the decompilation's source files of these bindings and helpers (src/MANIFEST.tsv) define one function under a different name than the manifest's,
           # which the option and class tables use
           ("RefCallAddBarrierClass", "RefAddBarrierClass"), ("RefCallAddBarrierObject", "RefAddBarrierObject"),
           ("RefCallBinocCut", "RefCallAddJsgKind41"), ("RefCallCallSequence", "_Z12Thunk_1070E0P5BASICiP4CRef"), ("RefCallPrime", "RefPrimeBomb"),
           ("RefCallSignalSequence", "F106D50"), ("RefCallWait", "F106CA8"), ("bevy_classes_c2cf880_105d58", "RefAddScriptContext"),
           ("func_00103328", "_Z12Thunk_103328P5BASICiP4CRef"), ("func_001033E0", "_Z12Thunk_1033E0P5BASICiP4CRef"), ("func_00104350", "_Z12Thunk_104350P5BASICiP4CRef"),
           ("func_00104D70", "RefAddTrigBombOid"), ("func_00104DF8", "RefAddTrigBombCid"), ("func_00104FE8", "F104FE8"), ("func_00105158", "F105158"),
           ("func_001052F0", "F1052F0"), ("func_00105398", "F105398"), ("func_00105508", "F105508"), ("func_001058F0", "RefLaunchSoAtTarget"),
           ("func_00105978", "RefPauseEmitter"), ("func_00105CD0", "RefRunGuardScriptIfActor"), ("func_00105F00", "RefFunc170BE0"),
           ("func_00106098", "_Z12Thunk_106098P5BASICiP4CRef"), ("func_001063A0", "F1063A0"), ("func_00106538", "F106538"), ("func_001065E0", "F1065E0"),
           ("func_0012D210", "_Z12FUN_0012D210P4ACT2"), ("func_00135D80", "_Z18SetBentleyAnimBaseP7BENTLEY"), ("func_0018D568", "_Z18SetJtStateFromKindP2JTj"),
           ("func_001F2758", "_Z12FUN_001f2758P2SO"), ("func_00210EB0", "_Z16BindTextConstantPcS_"),
           # the host's SetXfKind is C; its callers declare it as C++ (the object as an ALO or an SO)
           ("_Z9SetXfKindP3ALOP2XFi", "SetXfKind"), ("_Z9SetXfKindP2SOP2XFi", "SetXfKind"),
           # the sidebag and property readers call CRef's setters as C functions; the decompilation defines them as methods of CRef
           ("SetScriptValueObject", "_ZN4CRef8SetBasicEP5BASIC"), ("SetScriptValueBool", "_ZN4CRef7SetBoolEi"),
           ("CRef_SetF32", "_ZN4CRef6SetF32Ef"), ("SetScriptValueInt", "_ZN4CRef6SetS32Ei"),
           # the state machine's init option (the table at 0x2B0250 names it func_001049B0) is a C++ function in the decompilation
           ("func_001049B0", "_Z12Thunk_1049B0P5BASICiP4CRef"),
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
           ("BufferedFileStream_FOpenLocation", "_ZN25BufferedFileStream_184D6013FOpenLocationEP3Loc"),
           # CloneCloth declares the by-value matrix inverse as a C++ function (no extern "C"); the staging renames it, the host defines it as C.
           ("_Z26InvertMatrix4AffineByValuePK7MATRIX4", "InvertMatrix4AffineByValue"),
           # ConvertXfMatrix4 (the #127 draft) declares the matrix product by value over its own 64-byte type, as a C++ function; the host's is C
           ("_Z19__ml__FRC7MATRIX4T0RK9M4_22FF40S1_", "__ml__FRC7MATRIX4T0"),
           # the SDK math units (asinf and kin) call fabsf by its address name (0x244EF8); libm has it
           ("func_00244EF8", "fabsf"),
           # AddLo calls the root object's activation by a file-local name (a copy of the declaration, 0x1A5478), host code defines it under its address name
           ("func_00148300_1A5478", "UpdateSwLoActive"),
           # UpdateSnd's file renames the SDK's cycle counter and sound flush, and declares the first with a clock argument the function ignores.
           ("TickReadCount_1FD830", "TickReadCount"), ("snd_FlushSoundCommands_1FD830", "snd_FlushSoundCommands"),
           # functions that call themselves by a name of their own
           ("VisitTaskInOrder_self", "VisitTaskInOrder"), ("Warp_Start_self", "Warp_Start"),
           # units that name the C library's memset by the caller's address
           ("memset_16E228", "memset"), ("memset_171CF8", "memset"), ("memset_171D58", "memset"), ("memset_1C1D20", "memset"),
           # VU_VECTOR's constructor from a VECTOR, which its own unit defines as a C function
           ("_ZN9VU_VECTORC1ERK6VECTOR", "__9VU_VECTORRC6VECTOR"),
           # the packet builder's unit defines the method on a class of its own
           ("_ZN4VIFS16AddVifUnpackRefsE3UPKiPviPPS1_", "_ZN11VIFS_22701016AddVifUnpackRefsE3UPKiPviPPS1_"))

HOST_MODULE_NAMES = ("heap", "gs_services", "sdk_services", "varargs", "display_driver", "gifs_virtual", "ps2_float_c", "cd_services", "disc_data",
                     "memcard_services", "pad_services", "pad_source", "player_input", "input_script", "play_guide", "script_text", "settings", "options_menu", "save_messages", "sound_services", "sound_mixer", "backfills", "by_value_services", "constructor_list", "call_trace", "movie_services", "world_services", "camera_services", "vtable_services", "vu0_services", "stream_services", "sound_members", "option_services", "emitter_members", "segment_services", "glob_services", "geom_services", "so_services", "step_services", "emitmesh_services", "aseg_services", "member_services", "texture_files")


# the load request's read buffer and the two buffers retail names inside it (stream_services.cpp)
STREAM_DEFINES = ("B_002F7980", "B_00303980", "g_adrawentry", "B_003CF980", "g_sndsystem", "g_slotheapAmb", "g_slotheapStreamAmb")


def suffixed_data_aliases():
    """(suffixed name, base name) from the checkout's config/us/suffixed_globals.tsv: one source names a global by a suffixed copy
    (`B_003DD490_154E10`) that retail has as the same object; a host has no definition for it, and a placeholder of its own splits it."""
    path = host_build.source_checkout() / "config" / "us" / "suffixed_globals.tsv"
    if not path.exists():
        return ()
    return tuple((row["alias"], row["base"]) for row in host_build.sly2.read_tsv(path))


def build(out, explored=(), disc=None):
    """Build into `out` (emptied first: it must be a new directory, an empty one or an earlier build) and return the program's path."""
    out = Path(out)
    if not out.is_absolute():
        sys.exit("the build directory must be an absolute path: %s" % out)
    if out.exists() and (Path.cwd().is_relative_to(out) or (any(out.iterdir()) and not (out / BUILD_MARKER).exists())):
        sys.exit("refusing to empty %s: it is not a previous build of this program" % out)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    (out / BUILD_MARKER).write_text("a build directory of build_sly2.py: it may be emptied by the next build\n")
    vu1_programs.write_translation(disc, out / "vu1")
    modules = (host_build.HOST_MODULES + (("vu1_translated", out / "vu1"),) + tuple((name, host_build.HOST) for name in HOST_MODULE_NAMES)
               + (("disc_reader", host_build.RUNTIME), ("pad", ROOT / "port" / "platform"), ("audio", ROOT / "port" / "platform")))
    program = host_build.GS_DATA_ALIASES + PROGRAM.read_text() + "".join('extern "C" void %s() {}\n' % name for name in explored)
    return host_build.build_program(program, out, "sly2", units="all", tables=(), host_modules=modules, stubs=True,
                                      defined_by_program=tuple(host_build.HEAP_DEFINES) + STREAM_DEFINES + tuple(explored), allow_failed=True,
                                      aliases=ALIASES, data_aliases=suffixed_data_aliases())


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--source", help="the sly2-decomp checkout (default: OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp)")
    parser.add_argument("--out", required=True, help="absolute build directory")
    parser.add_argument("--explore", default="", help="NAME[,NAME]: functions to treat as doing nothing (an experiment, not the game)")
    parser.add_argument("--disc", default=os.environ.get("SLY2_DISC"), help="the retail disc image, to translate its VU1 programs (default: SLY2_DISC)")
    arguments = parser.parse_args()
    if arguments.source:
        os.environ["OPENTHIEVIUS_SOURCE_SLY2"] = str(Path(arguments.source).resolve())
    if not host_build.available():
        sys.exit("needs a sly2-decomp checkout, clang, clang++ and SDL3 (pkg-config)")
    print(build(arguments.out, tuple(name for name in arguments.explore.split(",") if name), arguments.disc))


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The VU1 microprograms of the player's disc, translated to C++ for the build (vu1_translate.cpp). What this writes is made from the game's data
and stays in the build's directory. Without a disc the table of programs is empty and the interpreter runs them all."""
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
HOST = ROOT / "port" / "sly2" / "host"
sys.path.insert(0, str(ROOT / "tools"))
import disc  # noqa: E402

MPG = 0x4A  # the VIF code that uploads up to 256 instructions
# The instructions the game starts each program at (MSCAL), seen while it runs, by the program's length. A start that is not here is interpreted.
STARTS = {1932: (0, 1476, 1485, 1494, 1501, 1503, 1520, 1529, 1643, 1733, 1781, 1878), 972: (0, 802, 845, 852, 905), 472: (0, 270), 292: (0, 231, 254),
          280: (0, 6, 12, 18, 24, 32, 40, 202)}
NO_PROGRAMS = """#include "vu1_native.h"
namespace sly2::host { void use_translated_vu1_programs() {} }
"""


def find_programs(executable):
    """The programs in an executable: runs of uploads that follow one another from address 0, each padded so that its data is aligned."""
    programs = []
    for start in range(0, len(executable) - 8, 4):
        if executable[start + 3] != MPG or executable[start:start + 3] != b"\0\0\0":  # the first upload is a whole one, to address 0
            continue
        program, at = b"", start
        while at + 4 <= len(executable):
            code = struct.unpack_from("<I", executable, at)[0]
            size = ((code >> 16 & 0xFF) or 256) * 8
            if code >> 24 != MPG or (code & 0xFFFF) * 8 != len(program) or at + 4 + size > len(executable):
                break
            program += executable[at + 4:at + 4 + size]
            at += 8 + size
        if len(program) > 256 * 8:
            programs.append(program)
    return programs


def write_translation(image, directory, compiler=("clang++", "-std=c++20")):
    """Writes DIRECTORY/vu1_translated.cpp for the programs of a disc image (None: none)."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    result = directory / "vu1_translated.cpp"
    programs = []
    if image:
        with disc.Disc(image) as opened:
            programs = find_programs(opened.read_file(opened.boot_name()))
    if not programs:
        result.write_text(NO_PROGRAMS)
        return 0
    translate(programs, [STARTS.get(len(program) // 8, (0,)) for program in programs], result, compiler)
    return len(programs)


def translate(programs, starts, result, compiler=("clang++", "-std=c++20")):
    directory = Path(result).parent
    translator = directory / "vu1_translate"
    subprocess.run([*compiler, "-O1", "-w", "-ffp-contract=off", "-I", str(HOST), str(ROOT / "port" / "tools" / "vu1_translate.cpp"), str(HOST / "vu1.cpp"),
                    "-o", str(translator)], check=True)
    arguments = []
    for number, (program, addresses) in enumerate(zip(programs, starts)):
        path = directory / ("vu1_program_%d.bin" % number)
        path.write_bytes(program)
        arguments += [str(path), ",".join(str(address * 8) for address in addresses)]
    with open(result, "w") as handle:
        subprocess.run([str(translator), *arguments], stdout=handle, stderr=subprocess.DEVNULL, check=True)

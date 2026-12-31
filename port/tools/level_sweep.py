#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Enters levels of Sly 2 in the port, several at once, walks and looks about, and says what went wrong in each.

    level_sweep.py [ROW ...] [--seconds N] [--at-once N] [--out DIRECTORY] [--task TASK]

For each level row: whether the game stopped, the textures and palettes read from where they are not (SLY2_TRACE_TEXTURES), and what the
graphics card's path does not do. The pictures, one a second, and the log stay in DIRECTORY/ROW (port/sly2/scratch/sweep: game imagery, never
committed). --task starts again at a task once the level is there. Without a ROW: all 44, about four minutes.
"""

import argparse
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = ROOT / "port" / "sly2" / "scratch"
LEVEL_ROWS = 44
FIRST_READ = 400  # of `level`: the title's loading is over
CONTROL = 1000    # most levels have given control by then
FAULT_MARKS = ("texture: ", "[warn] GPU GS", "[warn] software GS", "at 0x", "sly2: ")
NOT_FAULTS = ("texture: (", "sly2: option")  # a picture the game drew itself; SLY2_TRACE_OPTIONS is for these


def input_script(row, task=None):
    """Skips the memory card's questions, goes to the level, then walks and turns the camera all round."""
    lines = [f"{read} 4 square" for read in range(100, 260, 40)]
    lines.append(f"{FIRST_READ} 1 level {row}")
    if task is not None:
        lines.append(f"{CONTROL - 100} 1 restart {task}")
    for turn in range(12):
        start = CONTROL + turn * 120
        lines.append(f"{start} 60 camera {255 if turn % 6 < 4 else 0} {(128, 60, 200)[turn % 3]}")
        lines.append(f"{start + 40} 70 stick {(128, 255, 128, 0)[turn % 4]} {(0, 128, 255, 128)[turn % 4]}")
        lines.append(f"{start + 60} 4 cross")
    return "\n".join(lines) + "\n"


def faults(log):
    """The lines of a run's output that name a fault, each once, in their order."""
    found = [line for line in log.splitlines() if line.startswith(FAULT_MARKS) and not line.startswith(NOT_FAULTS)]
    return list(dict.fromkeys(found))


def run(row, arguments):
    directory = arguments.out / str(row)
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True)
    script = directory / "input.txt"
    script.write_text(input_script(row, arguments.task))
    command = [str(arguments.program), "--disc", str(arguments.disc), "--seconds", str(arguments.seconds), "--threads",
               "--input", str(script), "--screenshots", str(directory)]
    environment = dict(os.environ, SLY2_TRACE_TEXTURES="1", SLY2_TRACE_PLAY="1", SLY2_AUDIO_FILE=str(directory / "sound.wav"))
    with open(directory / "log.txt", "wb") as log:
        try:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=environment, timeout=arguments.seconds + 90, check=False)
        except subprocess.TimeoutExpired:
            log.write(b"\nsly2: did not end by itself\n")
    return faults((directory / "log.txt").read_text(errors="replace"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rows", nargs="*", type=int, metavar="ROW")
    parser.add_argument("--seconds", type=int, default=42)
    parser.add_argument("--at-once", type=int, default=max((os.cpu_count() or 4) * 3 // 5, 1))
    parser.add_argument("--out", type=Path, default=SCRATCH / "sweep")
    parser.add_argument("--task", type=int)
    parser.add_argument("--program", type=Path, default=SCRATCH / "loop" / "build" / "sly2")
    parser.add_argument("--disc", type=Path, default=SCRATCH / "sly2-us.iso")
    arguments = parser.parse_args()
    rows = arguments.rows or list(range(LEVEL_ROWS))
    arguments.out = arguments.out.resolve()  # the game changes its directory
    clean = 0
    with ThreadPoolExecutor(arguments.at_once) as pool:
        for row, found in zip(rows, pool.map(lambda row: run(row, arguments), rows)):
            clean += not found
            print(f"level {row}: {'clean' if not found else f'{len(found)} faults'}", flush=True)
            for line in found[:12]:
                print(f"  {line[:240]}")
    print(f"{clean} of {len(rows)} clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())

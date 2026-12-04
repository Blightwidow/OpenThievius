# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the native Sly 2 program (port/tools/build_sly2.py) and run it to its first stop.

    OPENTHIEVIUS_SOURCE_SLY2=<sly2-decomp> [SLY2_DISC=<disc image>] python3 tests/run_sly2_whole_game.py <absolute build directory> [--show] [--explore NAME[,NAME]]

A measure of how far the game's own start-up gets, not a playable build: the program stops at the first function the decompilation
does not define yet or at the first crash. The build takes a few minutes; the run is limited to 30 seconds.
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))
import build_sly2  # noqa: E402


def explore_names():
    """--explore NAME[,NAME...]: functions the run is to treat as doing nothing, to see how far the game goes past one that has no C yet
    (an experiment: the result is not the game's behaviour)."""
    for index, argument in enumerate(sys.argv):
        if argument == "--explore" and index + 1 < len(sys.argv):
            return tuple(name for name in sys.argv[index + 1].split(",") if name)
    return ()


def main():
    if len(sys.argv) < 2 or sys.argv[1].startswith("--"):
        sys.exit(__doc__)
    program = build_sly2.build(sys.argv[1], explore_names())
    command = [str(program), "--seconds", "30"] + (["--show"] if "--show" in sys.argv else [])
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=120)
    print("exit status", done.returncode)
    print(done.stdout[-800:])
    print("\n".join(line for line in done.stderr.splitlines() if "graphics:" not in line)[-1500:])


if __name__ == "__main__":
    main()

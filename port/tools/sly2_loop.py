#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One command that says how far the native Sly 2 program gets, and whether that is further or less far than before.

    python3 port/tools/sly2_loop.py check [--no-build] [--runs 3] [--seconds 30]
    python3 port/tools/sly2_loop.py syntax UNIT        # compiler errors of one staged unit, e.g. ac/Foo.cpp
    python3 port/tools/sly2_loop.py dropped            # staged units the last build has no object for
    python3 port/tools/sly2_loop.py history            # the progress so far, one line per commit that was checked

`check` builds (with the call trace), runs the program several times under a hard time limit and reports the furthest milestone
(port/sly2/agent/milestones.json) every run reached, how each run stopped, the units that did not compile and the typed edits that
no longer apply. The result is kept in port/sly2/scratch/loop/best.json; a result worse than it exits 1. A failed build exits 2.
Each check that is not worse adds a line to history.tsv and keeps its last picture and sound under frames/.

A milestone is a function that was called, a share of the picture that is not black, a peak of the sound the program wrote to
SLY2_AUDIO_FILE (16-bit PCM WAV, as a share of full scale), or every run lasting until its time limit.
"""
import argparse
import array
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SCRATCH = ROOT / "port" / "sly2" / "scratch"
MILESTONES = ROOT / "port" / "sly2" / "agent" / "milestones.json"
LOOP = SCRATCH / "loop"
BUILD = LOOP / "build"
BEST = LOOP / "best.json"
HISTORY = LOOP / "history.tsv"
SOURCE = Path(os.environ.get("OPENTHIEVIUS_SOURCE_SLY2") or SCRATCH / "sly2-snapshot")
DISC = Path(os.environ.get("SLY2_DISC") or SCRATCH / "sly2-us.iso")
TOLERANCE = 0.02  # run-to-run variation of the number of functions reached
HOST_FRAMES = ("sly2_host_trap", "CrashBoundary", "_sigtramp")

sys.path.insert(0, str(ROOT / "port" / "tools"))


def environment():
    """The environment of every build and run: the pinned checkout, a temporary directory outside /private/tmp (binaries there get
    killed on managed machines) and the call trace."""
    temporary = SCRATCH / "tmp"
    temporary.mkdir(parents=True, exist_ok=True)
    return dict(os.environ, OPENTHIEVIUS_SOURCE_SLY2=str(SOURCE), TMPDIR=str(temporary), SLY2_TRACE_CALLS="1", SLY2_OBJECT_CACHE=str(LOOP / "object-cache"))


def run_limited(command, limit, env):
    """(exit status or None on timeout, output). The whole process group dies with the time limit, so nothing is left behind."""
    log = LOOP / "command.log"
    with open(log, "w") as handle:
        process = subprocess.Popen(command, stdout=handle, stderr=subprocess.STDOUT, env=env, cwd=ROOT, start_new_session=True)
        try:
            status = process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            status = None
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                print("warning: process %d does not die" % process.pid)
    return status, log.read_text(errors="replace")


def parse_stop(status, output, seconds):
    """How a run stopped: a short kind, what it names, and the game frames of the backtrace (innermost first)."""
    frames = []
    for match in re.finditer(r"^\d+\s+sly2\s+0x[0-9a-f]+\s+(\S+) \+ \d+", output, re.MULTILINE):
        if not any(name in match.group(1) for name in HOST_FRAMES):
            frames.append(match.group(1))
    trap = re.search(r"called a function that has no host code: (\S+)", output)
    narrow = re.search(r"a host pointer \S+ was cast to a 32-bit int", output)
    fatal = re.search(r"the program died of signal (\d+)(?:\nat (0x[0-9a-f]+))?", output)
    if status is None:
        kind, detail = "hang", "killed at the hard time limit"
    elif trap:
        kind, detail = "missing function", trap.group(1)
    elif narrow:
        kind, detail = "narrowed pointer", ""
    elif fatal:
        kind, detail = "signal %s" % fatal.group(1), fatal.group(2) or ""
    elif status == 0:
        kind, detail = "ran", "%d seconds or the game returned" % seconds
    else:
        kind, detail = "exit %s" % status, ""
    return {"kind": kind, "detail": detail, "frames": frames[:12]}


def reached_functions(calls_text):
    """The function names of a --calls dump (order of first call: calls, frame, name)."""
    return [line.split()[2] for line in calls_text.splitlines() if not line.startswith("#") and len(line.split()) >= 3]


def names_function(symbol, wanted):
    """Whether a symbol is the function `wanted`: the plain C name (with or without the console compiler's __F suffix), or a C++
    mangling of it."""
    return symbol == wanted or symbol.startswith(wanted + "__F") or bool(re.match(r"_Z(N\d+\w+?)?%d%s(?!\d)" % (len(wanted), re.escape(wanted)), symbol))


def audio_peak(path):
    """The loudest sample of a 16-bit PCM WAV as a share of full scale; 0 when there is no sound file or it is cut short."""
    try:
        with wave.open(str(path), "rb") as sound:
            if sound.getsampwidth() != 2:
                return 0.0
            samples = array.array("h", sound.readframes(sound.getnframes()))
    except (OSError, EOFError, wave.Error, ValueError):
        return 0.0
    return max((abs(sample) for sample in samples), default=0) / 32768.0


def furthest_milestone(milestones, functions, picture, audio=0.0, lasted=False):
    """The number of leading milestones reached. A milestone names a function that must have been called, or a share of the last
    picture that must not be black."""
    count = 0
    for milestone in milestones:
        if "function" in milestone:
            if not any(names_function(symbol, milestone["function"]) for symbol in functions):
                break
        elif "picture" in milestone:
            if picture < milestone["picture"]:
                break
        elif "audio" in milestone:
            if audio < milestone["audio"]:
                break
        elif not lasted:
            break
        count += 1
    return count


def picture_share(path):
    """The share of pixels of a binary PPM that are not black; 0 when there is no picture."""
    if not path.exists():
        return 0.0
    data = path.read_bytes()
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", data)
    if not header:
        return 0.0
    pixels = data[header.end():]
    total = len(pixels) // 3
    lit = sum(1 for offset in range(0, total * 3, 3) if max(pixels[offset:offset + 3]) > 8)
    return lit / total if total else 0.0


def worse(result, best):
    """Why `result` is worse than `best`, as a list of sentences (empty when it is not)."""
    reasons = []
    if result["milestone"] < best["milestone"]:
        reasons.append("milestone %d, was %d" % (result["milestone"], best["milestone"]))
    elif result["milestone"] == best["milestone"] and result["functions"] < best["functions"] * (1 - TOLERANCE):
        reasons.append("%d functions reached, was %d" % (result["functions"], best["functions"]))
    new = sorted(set(result["dropped"]) - set(best["dropped"]))
    if new:
        reasons.append("units stopped compiling: %s" % ", ".join(new[:5]))
    stale = sorted(set(result["skipped_edits"]) - set(best["skipped_edits"]))
    if stale:
        reasons.append("typed edits stopped applying: %s" % "; ".join(stale[:3]))
    return reasons


def staged_root():
    root = BUILD / "stage"
    if (root / "src").is_dir():
        return root
    return next(path.parent for path in sorted(root.rglob("src")) if path.is_dir())


def dropped_units():
    """Staged units the last build has no object for: they did not compile, and their functions became traps."""
    source = staged_root() / "src"
    return sorted(relative for relative in (path.relative_to(source).as_posix() for path in source.rglob("*")
                                            if path.suffix in (".c", ".cpp"))
                  if not (BUILD / "objects" / (relative.replace("/", "__") + ".o")).exists())


def syntax(unit):
    import link_report
    import stage_sly2
    staged = staged_root()
    path = staged / "src" / unit
    language = ["-x", "c", "-std=gnu89"] if path.suffix == ".c" else ["-x", "c++", "-std=gnu++98"]
    language += link_report.WRITABLE_RODATA if unit.startswith("rodata/") else []
    return subprocess.run([stage_sly2.width_debt.clang_executable(), "-fsyntax-only", "-fno-exceptions", "-fno-rtti",
                           "-I", str(staged / "include"), "-I", str(staged / "src"), *language, str(path)]).returncode


def build():
    print("building (several minutes)...", flush=True)
    started = time.time()
    status, output = run_limited([sys.executable, str(ROOT / "port" / "tools" / "build_sly2.py"), "--source", str(SOURCE),
                                  "--out", str(BUILD), "--disc", str(DISC)], 1800, environment())
    (LOOP / "build.log").write_text(output)
    if status != 0:
        print("BUILD FAILED (%s), end of %s:\n%s" % (status, LOOP / "build.log", output[-4000:]))
        sys.exit(2)
    import object_cache
    object_cache.prune(LOOP / "object-cache")
    print("build: ok in %d s (%s)" % (time.time() - started, LOOP / "build.log"))


def run_once(index, seconds, milestones):
    calls = LOOP / ("calls-%d.txt" % index)
    screenshot = LOOP / ("frame-%d.ppm" % index)
    sound = LOOP / ("sound-%d.wav" % index)
    for leftover in (calls, screenshot, sound):
        leftover.unlink(missing_ok=True)
    env = dict(environment(), SLY2_CALLS_ON_CRASH=str(calls), SLY2_AUDIO_FILE=str(sound))
    status, output = run_limited([str(BUILD / "sly2"), "--disc", str(DISC), "--seconds", str(seconds), "--calls", str(calls),
                                  "--screenshot", str(screenshot), "--threads"], seconds + 90, env)
    (LOOP / ("run-%d.log" % index)).write_text(output)
    functions = reached_functions(calls.read_text()) if calls.exists() else []
    picture = picture_share(screenshot)
    audio = audio_peak(sound)
    stop = parse_stop(status, output, seconds)
    return {"stop": stop, "functions": len(functions), "picture": picture, "audio": audio,
            "milestone": furthest_milestone(milestones, functions, picture, audio, stop["kind"] == "ran")}


def check(arguments):
    for required in (SOURCE, DISC):
        if not required.exists():
            sys.exit("missing: %s" % required)
    LOOP.mkdir(parents=True, exist_ok=True)
    if not arguments.no_build:
        build()
    milestones = json.loads(MILESTONES.read_text())
    runs = [run_once(index, arguments.seconds, milestones) for index in range(1, arguments.runs + 1)]
    log = (LOOP / "build.log").read_text(errors="replace") if (LOOP / "build.log").exists() else ""
    result = {"milestone": min(run["milestone"] for run in runs), "functions": min(run["functions"] for run in runs),
              "picture": min(run["picture"] for run in runs), "audio": min(run["audio"] for run in runs), "dropped": dropped_units(),
              "skipped_edits": sorted(set(re.findall(r"^typed edits skipped: (.+)$", log, re.MULTILINE))),
              "stops": [run["stop"] for run in runs]}
    for index, run in enumerate(runs, 1):
        stop = run["stop"]
        print("run %d: %s %s | milestone %d | %d functions | picture %.1f%% | sound %.1f%% | %s" % (
            index, stop["kind"], stop["detail"], run["milestone"], run["functions"], run["picture"] * 100, run["audio"] * 100,
            LOOP / ("run-%d.log" % index)))
        print("  " + " <- ".join(stop["frames"][:6]) if stop["frames"] else "  (no backtrace)")
    reached = milestones[result["milestone"] - 1]["name"] if result["milestone"] else "none"
    upcoming = milestones[result["milestone"]]["name"] if result["milestone"] < len(milestones) else "none: add one"
    print("MILESTONE %d/%d: %s. Next: %s" % (result["milestone"], len(milestones), reached, upcoming))
    print("units that do not compile: %d | typed edits skipped: %d" % (len(result["dropped"]), len(result["skipped_edits"])))
    for edit in result["skipped_edits"]:
        print("  skipped: %s" % edit)
    best = json.loads(BEST.read_text()) if BEST.exists() else None
    reasons = worse(result, best) if best else []
    if reasons:
        print("WORSE than best: " + " | ".join(reasons))
        return 1
    BEST.write_text(json.dumps(result, indent=1))
    record(result)
    print("not worse than best; saved %s" % BEST)
    return 0


def history_line(when, commit, result):
    stop = result["stops"][0]
    return "%s\t%s\t%d\t%d\t%.1f\t%.1f\t%s %s\n" % (when, commit, result["milestone"], result["functions"], result["picture"] * 100,
                                                      result["audio"] * 100, stop["kind"], stop["detail"])


def record(result):
    """Adds the result to the history and keeps the first run's picture and sound under the commit's name."""
    commit = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    with open(HISTORY, "a") as handle:
        handle.write(history_line(time.strftime("%Y-%m-%d %H:%M"), commit, result))
    frames = LOOP / "frames"
    frames.mkdir(exist_ok=True)
    for name, extension in (("frame-1.ppm", ".ppm"), ("sound-1.wav", ".wav")):
        if (LOOP / name).exists():
            shutil.copy(LOOP / name, frames / (commit + extension))


def history():
    print("when\tcommit\tmilestone\tfunctions\tpicture %\tsound %\tstop")
    print(HISTORY.read_text() if HISTORY.exists() else "(no check recorded yet)", end="")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check")
    checking.add_argument("--no-build", action="store_true")
    checking.add_argument("--runs", type=int, default=3)
    checking.add_argument("--seconds", type=int, default=30)
    commands.add_parser("history")
    commands.add_parser("syntax").add_argument("unit")
    commands.add_parser("dropped")
    arguments = parser.parse_args(argv)
    if arguments.command == "check":
        return check(arguments)
    if arguments.command == "history":
        return history()
    if arguments.command == "syntax":
        return syntax(arguments.unit)
    print("\n".join(dropped_units()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

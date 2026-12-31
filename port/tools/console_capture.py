# SPDX-License-Identifier: AGPL-3.0-or-later
"""Captures of the original Sly 2, to compare the port with: pictures, sound, a trace of the play and a save state, from an input script.

    console_capture.py build                       copy the emulator's source to the scratch folder, add our driver, build its runner
    console_capture.py run NAME --input FILE --seconds N [--from STATE] [--every FRAMES] [--state FILE]
    console_capture.py compare NAME --log FILE [--out PICTURE] [--moments N] [--task TASK [--within READS]]   both games' pictures of the same moments, side by side

The emulator, its BIOS and the disc are the owner's; port/sly2/scratch/reference/README.md says where they are, and nothing is written there. What
is added to the emulator's copy is port/sly2/capture (its header explains how it works) and the few lines of ADDITIONS below. No window opens and
nothing is played through the speakers. A capture goes to port/sly2/scratch/reference/NAME:

    picture-NNNNNN.png   the picture after that many frames          sound.wav   the console's sound output, 48 kHz stereo
    trace.log            the play, in the words of the port's SLY2_TRACE_PLAY, and the read of the controller and the sample of each picture
    end.p2s              the state at the end, for --from; the reads of the controller in a script count from the start of the run that uses it
`compare` takes the log and the pictures of the port's run of the same script (SLY2_TRACE_PLAY=1, --screenshots DIRECTORY, --fps 60). Loading takes
another time in each, so a moment is a number of reads after the last task that both opened, not a time since the start.
"""

import argparse
import bisect
import os
import re
import shutil
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = ROOT / "port/sly2/scratch"
EMULATOR = SCRATCH / "emulator"
SOURCE, BUILD, HOME = EMULATOR / "source", EMULATOR / "build", EMULATOR / "home"
RUNNER = BUILD / "pcsx2-eerunner/pcsx2-eerunner"
REFERENCE = SCRATCH / "reference"
DISC = SCRATCH / "sly2-us.iso"
FRAMES_PER_SECOND = 59.94
BUILD_FOLDERS = {"build", "bin", ".git"}  # of the owner's copy: not needed, or taken apart
MARK = "added by console_capture.py"

# (file, the line to add before or after, as a pattern that matches one line, where, the text)
ADDITIONS = [
    ("pcsx2-eerunner/CMakeLists.txt", r"add_executable\(pcsx2-eerunner\)", "after",
     f"""# {MARK}
target_sources(pcsx2-eerunner PRIVATE "{ROOT}/port/sly2/capture/console_capture.cpp" "{ROOT}/port/sly2/host/input_script.cpp" "{ROOT}/port/platform/pad.cpp")
target_include_directories(pcsx2-eerunner PRIVATE "{ROOT}/port/sly2/capture" "{ROOT}/port/sly2/host" "{ROOT}/port")
target_compile_features(pcsx2-eerunner PRIVATE cxx_std_20)"""),
    ("pcsx2-eerunner/Main.cpp", r"\s*switch \(s_mode\)", "before", f"if (capture_wanted()) code = run_capture(); else // {MARK}"),
    ("pcsx2-eerunner/Main.cpp", r"\s*cputhread\.join\(\);", "before", f"if (capture_wanted()) wait_for_capture(); // {MARK}"),
    ("pcsx2-eerunner/Main.cpp", r"\s*VMManager::Internal::CPUThreadShutdown\(\);", "after", f"capture_finished(); // {MARK}"),
    ("pcsx2-eerunner/Main.cpp", r"#include <algorithm>", "after", f'#include "console_capture.h" // {MARK}'),
    ("pcsx2/SPU2/Mixer.cpp", r'#include "SPU2/spu2.h"', "after", f"extern void (*g_capture_sound)(int left, int right); // {MARK}"),
    ("pcsx2/SPU2/Mixer.cpp", r"\s*spu2Output\(Out\);", "before", f"if (g_capture_sound) g_capture_sound(Out.Left, Out.Right); // {MARK}"),
]


def with_addition(text, pattern, where, addition):
    """The text with the addition beside the one line that matches, or as it was when the addition is there already."""
    if addition in text:
        return text
    lines = text.split("\n")
    places = [index for index, line in enumerate(lines) if re.fullmatch(pattern, line)]
    if len(places) != 1:
        raise SystemExit(f"{pattern}: {len(places)} lines match, not one; the emulator's source has changed")
    lines.insert(places[0] + (where == "after"), addition)
    return "\n".join(lines)


def documented_path(label, readme=None):
    """A path the reference folder's README.md names on the line that starts with the label."""
    text = (readme or REFERENCE / "README.md").read_text()
    found = re.search(rf"^- {re.escape(label)}[^`\n]*`(/[^`]+)`", text, re.MULTILINE)
    if found is None:
        raise SystemExit(f"{REFERENCE / 'README.md'} has no line '- {label}: `PATH`'")
    return Path(found[1])


def dependencies():
    """The libraries the owner built beside the emulator."""
    return documented_path("Emulator source and its Release build").parent / "armsx2-deps"


def copy_source(original):
    SOURCE.mkdir(parents=True)
    for entry in original.iterdir():
        if entry.name not in BUILD_FOLDERS:
            (shutil.copytree if entry.is_dir() else shutil.copy2)(entry, SOURCE / entry.name)
    shutil.copytree(original / "bin", SOURCE / "bin")


def build():
    original = documented_path("Emulator source and its Release build")
    if not SOURCE.is_dir():
        copy_source(original)
    for name, pattern, where, addition in ADDITIONS:
        path = SOURCE / name
        text = path.read_text()
        changed = with_addition(text, pattern, where, addition)
        if changed != text:
            path.write_text(changed)
    if not (BUILD / "build.ninja").is_file():
        subprocess.run(["cmake", "-S", SOURCE, "-B", BUILD, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_PREFIX_PATH={dependencies()}",
                        "-DENABLE_QT_UI=OFF", "-DENABLE_TESTS=OFF", "-DENABLE_EERUNNER=ON", "-DENABLE_RECOMPILER_TEST_HOOKS=ON", "-DDISABLE_ADVANCE_SIMD=ON"], check=True)
    subprocess.run(["ninja", "-C", BUILD, "pcsx2-eerunner"], check=True)
    # The program looks for its data beside itself.
    for data in [SOURCE / "bin/resources", *(original / "build/pcsx2-qt").glob("*.metallib")]:
        link = RUNNER.parent / data.name
        if not link.is_symlink():
            link.symlink_to(data)


def prepare_home():
    """A data folder of our own. The emulator writes the console's settings beside the BIOS, so the folder is ours and the BIOS a link in it."""
    data = HOME / "Library/Application Support/ARMSX2" if sys.platform == "darwin" else HOME / ".config/ARMSX2"
    folder = data / "bios"
    folder.mkdir(parents=True, exist_ok=True)
    for image in documented_path("BIOS").glob("*.bin"):
        if not (folder / image.name).is_symlink():
            (folder / image.name).symlink_to(image)


def run(options):
    if not RUNNER.is_file():
        raise SystemExit("build the emulator first: console_capture.py build")
    prepare_home()
    directory = REFERENCE / options.name
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("picture-*.png"):
        old.unlink()
    state = options.state or directory / "end.p2s"
    settings = {"CAPTURE_DIRECTORY": directory, "CAPTURE_FRAMES": round(options.seconds * FRAMES_PER_SECOND), "CAPTURE_EVERY": options.every,
                "CAPTURE_STATE": state.resolve(), "HOME": HOME, "XDG_CONFIG_HOME": HOME / ".config",
                "DYLD_LIBRARY_PATH": dependencies() / "lib"}
    if options.input:
        settings["CAPTURE_SCRIPT"] = options.input.resolve()
    if options.watch:
        settings["CAPTURE_WATCH"] = options.watch
    if options.start:
        settings["CAPTURE_FROM"] = options.start.resolve()
    environment = os.environ | {name: str(value) for name, value in settings.items()}
    command = [RUNNER, "--mkstate", state.resolve(), "--frames", "1", "--iso", DISC.resolve(), "--renderer", "sw"]
    for setting in ["EmuCore/GS/ScreenshotSize=1", "EmuCore/Speedhacks/vuThread=true", "EmuCore/EnableFastBoot=true"] + options.set:
        command += ["--set", setting]
    with open(directory / "emulator.log", "w") as log:
        status = subprocess.run(command, env=environment, stdout=log, stderr=subprocess.STDOUT, cwd=EMULATOR).returncode
    pictures = len(list(directory.glob("picture-*.png")))
    print(f"{directory}: {pictures} pictures, exit status {status}")
    return status


def moments_of(log):
    """The read at which each task opened (the first time), and the pictures as (read, name), of a trace of either game."""
    opened, pictures = {}, []
    for line in log.splitlines():
        if found := re.match(r"play: read (\d+) task (\d+) open", line):
            opened.setdefault(int(found[2]), int(found[1]))
        elif found := re.match(r"play: picture (.+) at read (\d+)", line):
            pictures.append((int(found[2]), found[1]))
        elif found := re.match(r"capture: frame (\d+), read (\d+)", line):
            pictures.append((int(found[2]), f"picture-{int(found[1]):06d}.png"))
    return opened, pictures


def pairs_of(console, port, furthest=45):
    """(task, reads after it opened, the console's picture, the port's) for each picture of the console with one of the port near that moment."""
    opened, pictures = console
    port_opened, port_pictures = port
    shared = sorted((read, task) for task, read in opened.items() if task in port_opened)
    port_order = sorted(port_opened[task] for _, task in shared)
    pairs = []
    for read, name in pictures:
        before = [entry for entry in shared if entry[0] <= read]
        if not before or not port_pictures:
            continue
        start, task = before[-1]
        wanted = port_opened[task] + read - start
        after = bisect.bisect_right(port_order, port_opened[task])
        if after < len(port_order) and wanted >= port_order[after]:
            continue  # the port has gone on to the next task by then
        nearest = min(port_pictures, key=lambda picture: abs(picture[0] - wanted))
        if abs(nearest[0] - wanted) <= furthest:
            pairs.append((task, read - start, name, nearest[1]))
    return pairs


def read_png(data):
    """(width, height, rows of RGB bytes) of an 8-bit RGB or RGBA picture without interlacing."""
    place, packed, header = 8, b"", None
    while place < len(data):
        size, kind = int.from_bytes(data[place:place + 4], "big"), data[place + 4:place + 8]
        body = data[place + 8:place + 8 + size]
        place += size + 12
        if kind == b"IHDR":
            header = int.from_bytes(body[:4], "big"), int.from_bytes(body[4:8], "big"), body[8], body[9], body[12]
        elif kind == b"IDAT":
            packed += body
    width, height, depth, colours, interlace = header
    if depth != 8 or colours not in (2, 6) or interlace:
        raise ValueError("not an 8-bit RGB or RGBA picture")
    size = 3 if colours == 2 else 4
    raw, stride, above, rows = zlib.decompress(packed), width * size, bytearray(width * size), []
    for start in range(0, height * (stride + 1), stride + 1):
        kind, row = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        if kind == 2:
            row = bytearray((value + up) & 255 for value, up in zip(row, above))
        elif kind:
            for index in range(stride):
                left = row[index - size] if index >= size else 0
                up, corner = above[index], above[index - size] if index >= size else 0
                if kind == 1:
                    guess = left
                elif kind == 3:
                    guess = (left + up) // 2
                else:
                    guess = min((left, up, corner), key=lambda value: abs(left + up - corner - value))
                row[index] = (row[index] + guess) & 255
        above = row
        rows.append(bytes(row) if size == 3 else b"".join(row[index:index + 3] for index in range(0, stride, 4)))
    return width, height, rows


def read_ppm(data):
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", data)
    width, height = int(header[1]), int(header[2])
    return width, height, [data[header.end() + row * width * 3:header.end() + (row + 1) * width * 3] for row in range(height)]


def resized(picture, width, height):
    """The nearest pixels, as rows."""
    old_width, old_height, rows = picture
    columns = [column * old_width // width * 3 for column in range(width)]
    return [b"".join(row[column:column + 3] for column in columns) for row in (rows[line * old_height // height] for line in range(height))]


def write_png(path, rows):
    chunks = [(b"IHDR", (len(rows[0]) // 3).to_bytes(4, "big") + len(rows).to_bytes(4, "big") + bytes([8, 2, 0, 0, 0])),
              (b"IDAT", zlib.compress(b"".join(b"\0" + row for row in rows))), (b"IEND", b"")]
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(len(body).to_bytes(4, "big") + kind + body + zlib.crc32(kind + body).to_bytes(4, "big") for kind, body in chunks))


def compare(options, width=426, height=320, in_a_row=2):
    directory = REFERENCE / options.name
    pairs = pairs_of(moments_of((directory / "trace.log").read_text()), moments_of(options.log.read_text(errors="replace")))
    if options.task is not None:
        pairs = [pair for pair in pairs if pair[0] == options.task and pair[1] <= options.within]
    if not pairs:
        print("no moment that both games have a picture of")
        return 1
    count = min(options.moments, len(pairs))
    chosen = [pairs[index * len(pairs) // count] for index in range(count)]
    cells = []
    for index, (task, reads, console, port) in enumerate(chosen):
        print(f"{index + 1}: {reads} reads after task {task} opened: {console}, {port}")
        both = resized(read_png((directory / console).read_bytes()), width, height), resized(read_ppm(Path(port).read_bytes()), width, height)
        cells.append([left + right for left, right in zip(*both)])
    blank = [bytes(width * 6)] * height
    rows = []
    for start in range(0, count, in_a_row):
        line = (cells[start:start + in_a_row] + [blank] * in_a_row)[:in_a_row]
        rows += [b"\xff\xff\xff\xff\xff\xff".join(parts) for parts in zip(*line)]
    out = options.out or directory / "compare.png"
    write_png(out, rows)
    print(f"{out}: {in_a_row} moments in a row, the console on the left of each")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build")
    capture = commands.add_parser("run")
    capture.add_argument("name")
    capture.add_argument("--input", type=Path, help="an input script of the port (port/sly2/input)")
    capture.add_argument("--seconds", type=float, required=True, help="of the console's time")
    capture.add_argument("--from", dest="start", type=Path, help="a save state to start from, in place of the disc's start")
    capture.add_argument("--state", type=Path, help="where to write the state at the end (NAME/end.p2s)")
    capture.add_argument("--every", type=int, default=60, help="frames between two pictures, 0 for none (60)")
    capture.add_argument("--set", action="append", default=[], metavar="SECTION/KEY=VALUE", help="a setting of the emulator")
    comparison = commands.add_parser("compare")
    comparison.add_argument("name")
    comparison.add_argument("--log", type=Path, required=True, help="what the port printed")
    comparison.add_argument("--out", type=Path, help="the picture to write (NAME/compare.png)")
    comparison.add_argument("--moments", type=int, default=8)
    comparison.add_argument("--task", type=int, help="only the moments after this task opened")
    comparison.add_argument("--within", type=int, default=1 << 30, metavar="READS", help="with --task: and no later than this")
    capture.add_argument("--watch", metavar="WORDS", help='words of the memory to log with each picture, as in "0x3E138C+0xF04 0x2DE50C"')
    options = parser.parse_args()
    return build() if options.command == "build" else run(options) if options.command == "run" else compare(options)


if __name__ == "__main__":
    sys.exit(main())

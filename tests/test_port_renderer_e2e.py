# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build and run the native packet-to-framebuffer E2E without game assets."""

import math
import os
import re
import struct
import subprocess
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from time import monotonic


ROOT = Path(__file__).resolve().parents[1]


class NativeRendererE2E(unittest.TestCase):
    def test_gif_packet_renders_in_headless_opengl(self):
        cmake = os.environ.get("CMAKE", "cmake")
        build_dir = os.environ.get("OPENTHIEVIUS_E2E_BUILD_DIR")
        context = nullcontext(build_dir) if build_dir else tempfile.TemporaryDirectory(
            prefix="openthievius-renderer-e2e-"
        )
        with context as temporary:
            build = Path(temporary) if temporary else Path(build_dir)
            subprocess.run(
                [cmake, "-S", str(ROOT / "port"), "-B", str(build),
                 "-DCMAKE_BUILD_TYPE=Release"],
                check=True,
                timeout=120,
            )
            subprocess.run(
                [cmake, "--build", str(build), "--target", "port_renderer_e2e", "-j2"],
                check=True,
                timeout=600,
            )
            executable = build / "port_renderer_e2e"
            result = subprocess.run(
                [str(executable)],
                capture_output=True,
                text=True,
                timeout=30,
                env={**os.environ, "LIBGL_ALWAYS_SOFTWARE": "1"},
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("ok:", result.stdout)
            self.assertIn("decoded one GS point into 6 vertices", result.stdout)
            self.assertIn("red framebuffer pixels", result.stdout)

    def test_native_sly_starts_and_draws_headlessly(self):
        launcher = _native_launcher()
        elf = _retail_elf()
        disc = os.environ.get("OPENTHIEVIUS_SLY_DISC")
        missing = [name for name, value in (
            ("native 32-bit SDL launcher", launcher),
            ("retail Sly ELF", elf),
            ("retail Sly disc image", Path(disc) if disc else None),
        ) if value is None or not value.is_file()]
        if missing:
            self.skipTest("set OPENTHIEVIUS_NATIVE_LAUNCHER, OPENTHIEVIUS_SLY_ELF, and "
                           "OPENTHIEVIUS_SLY_DISC; unavailable: " + ", ".join(missing))

        launcher = Path(launcher)
        elf = Path(elf)
        disc = Path(disc)
        self.assertEqual(launcher.read_bytes()[:5], b"\x7fELF\x01",
                         "native launcher must be a 32-bit ELF, not an emulator")
        output = ROOT / "build" / "port" / "native-e2e"
        frames = output / "frames"
        frames.mkdir(parents=True, exist_ok=True)
        log_path = output / "native-e2e.log"
        for stale in frames.glob("sly1-native-frame-*.ppm"):
            stale.unlink()
        environment = {
            **os.environ,
            "SDL_VIDEODRIVER": "offscreen",
            "OPENRAC_STARTUP_TRACE": "1",
            "OPENRAC_TEST_EXIT_AFTER_PRESENTS": "600",
            "OPENRAC_DUMP_NATIVE_FRAMES": "1",
            "OPENRAC_DUMP_NATIVE_FRAME_DIR": str(frames),
            "OPENRAC_DUMP_NATIVE_FRAME_MIN_BYTES": "1",
            "OPENRAC_DUMP_NATIVE_FRAME_SKIP": "300",
            "OPENRAC_DUMP_NATIVE_FRAME_STRIDE": "30",
        }
        started = monotonic()
        timed_out = False
        with log_path.open("wb") as log:
            try:
                result = subprocess.run([str(launcher), str(elf), str(disc)], cwd=ROOT,
                                        env=environment, stdout=log, stderr=subprocess.STDOUT,
                                        timeout=120)
            except subprocess.TimeoutExpired:
                timed_out = True
        elapsed = monotonic() - started
        transcript = log_path.read_text(errors="replace")
        self.assertFalse(timed_out, "native launcher exceeded 120 seconds; see " + str(log_path))
        self.assertEqual(result.returncode, 0, transcript[-12000:])
        self.assertIn("native host32: retail data and ISO mapped", transcript)
        self.assertIn("[native startup]", transcript)
        frame_counts = [int(value) for value in re.findall(r"game_frames=(\d+)", transcript)]
        self.assertTrue(frame_counts, "native startup status was not recorded:\n" + transcript[-12000:])
        cd_reads = [int(value) for value in re.findall(r"cd_reads=(\d+)", transcript)]
        accepted_dma = [int(value) for value in re.findall(r"accepted=(\d+)", transcript)]
        self.assertTrue(cd_reads and max(cd_reads) > 0, "the game did not read its disc")
        self.assertTrue(accepted_dma and max(accepted_dma) > 0,
                        "the native graphics path accepted no DMA packets")

        captures = sorted(frames.glob("sly1-native-frame-*.ppm"))
        self.assertTrue(captures, "no native frames were captured; see log:\n" + transcript[-12000:])
        best_nonblack = best_bright = best_blue = 0
        for capture in captures:
            width, height, rgb = _read_ppm(capture)
            self.assertEqual((width, height), (960, 720), f"unexpected frame size: {capture}")
            nonblack = bright = blue_border = 0
            for red, green, blue in zip(rgb[0::3], rgb[1::3], rgb[2::3]):
                nonblack += red > 8 or green > 8 or blue > 8
                bright += red > 140 and green > 140 and blue > 140
                blue_border += blue > 60 and blue > red * 1.5 and blue > green * 1.15
            best_nonblack = max(best_nonblack, nonblack)
            best_bright = max(best_bright, bright)
            best_blue = max(best_blue, blue_border)
        self.assertGreater(best_nonblack, 960 * 720 // 100,
                           "captured frames are black or nearly black")
        self.assertGreater(best_bright, 960 * 720 // 100,
                           "captured frame has no substantial visible text")
        self.assertGreater(best_blue, 500, "captured frame lacks the expected blue UI border")
        print(f"native E2E: cd_reads={max(cd_reads)}, accepted_dma={max(accepted_dma)}, "
              f"reported_game_frames={max(frame_counts)}, captures={len(captures)}, "
              f"bright_pixels={best_bright}, blue_border_pixels={best_blue}, {elapsed:.1f}s; "
              f"{output}")

    @unittest.skipUnless(os.environ.get("OPENTHIEVIUS_TEST_NORMAL_BOOT") == "1",
                         "opt in to the normal Paris control run")
    def test_normal_paris_controls(self):
        launcher, elf = _native_launcher(), _retail_elf()
        disc = Path(os.environ.get("OPENTHIEVIUS_SLY_DISC", ""))
        self.assertTrue(all(path and path.is_file() for path in (launcher, elf, disc)),
                        "normal boot requires the native launcher, retail ELF and disc")
        environment = {k: v for k, v in os.environ.items() if not k.startswith("OPENRAC_")}
        environment.update({
            "SDL_VIDEODRIVER": "offscreen", "OPENRAC_STARTUP_TRACE": "1",
            "OPENRAC_TEST_DRIVE_MENU": "1", "OPENRAC_TEST_NORMAL_BOOT": "1",
            "OPENRAC_TRACE_TURN_HEADING": "1", "OPENRAC_TRACE_ENTRY_QUEUE": "1",
            "OPENRAC_TEST_WAIT_FOR_LOCOMOTION": "1", "OPENRAC_TEST_STICK_AFTER_GAMEPLAY": "1",
            "OPENRAC_TEST_STICK_HOLD_FRAMES": "60", "OPENRAC_TEST_JUMP_AFTER_RELEASE": "1",
            "OPENRAC_TEST_EXIT_AFTER_PRESENTS": "3600",
        })
        result = subprocess.run([launcher, elf, disc, "--trace"], cwd=ROOT, env=environment,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", timeout=245)
        self.assertEqual(result.returncode, 0, result.stdout[-2000:])
        self._check_paris_controls(result.stdout)

    def _check_paris_controls(self, log):
        self.assertNotIn("missing compiled function", log)
        self.assertNotIn("forcing level entry", log)
        self.assertIn("[menu-driver] Start 1 at ui=3", log)
        self.assertIn("[menu-driver] Start 2 at ui=1", log)
        self.assertIn("[native caption]", log)
        markers = ("injected left stick", "reversed left stick", "released left stick", "jump Cross")
        phases = [[] for _ in markers]
        phase = -1
        player = None

        def decode(bits):
            return struct.unpack("<f", struct.pack("<I", int(bits, 16)))[0]

        for line in log.splitlines():
            if phase + 1 < len(markers) and "[test-input] " + markers[phase + 1] in line:
                phase += 1
            if phase < 0 or "[native control state]" not in line:
                continue
            fields = dict(re.findall(r"(\w+)=([^ ]+)", line))
            if player is None:
                player = fields["self"]
            self.assertEqual(fields["self"], player)
            self.assertEqual(fields["pad"], fields["real_pad"])
            self.assertEqual(int(fields["routing"], 16), 7)
            self.assertEqual(int(fields["entry_queue"], 16), 0)
            stick = decode(fields["stick_x"])
            pos = tuple(map(decode, fields["position"].split(",")))
            self.assertTrue(all(map(math.isfinite, pos)))
            phases[phase].append((stick, pos, int(fields["ground"]), int(fields["state"])))

        travel = []
        for sign, samples in zip((1, -1), phases):
            points = [p for x, p, ground, state in samples
                      if x * sign > 0.9 and ground and state in (0, 1, 5)]
            self.assertGreater(len(points), 5, f"insufficient grounded samples for {sign}")
            self.assertLess(max(math.dist(a, b) for a, b in zip(points, points[1:])), 100)
            delta = tuple(b - a for a, b in zip(points[0][:2], points[-1][:2]))
            self.assertGreater(math.hypot(*delta), 10)
            travel.append(delta)
        self.assertLess(sum(a * b for a, b in zip(*travel)), 0, "travel did not reverse")
        idle = [p for x, p, ground, state in phases[2] if not x and ground and state == 0]
        self.assertGreaterEqual(len(idle), 4, "no grounded stop after release")
        self.assertLess(max(math.dist(p, idle[-1]) for p in idle[-4:]), 1)
        airborne = False
        for _, p, ground, state in phases[3]:
            if not ground and state == 2 and p[2] > idle[-1][2] + 10:
                airborne = True
            if airborne and ground and state == 0 and abs(p[2] - idle[-1][2]) < 5:
                return
        self.fail("no jump followed by a grounded landing")

    def test_native_sly_loads_multiple_levels_headlessly(self):
        """Probe one level from each world and require gameplay to start."""
        launcher = _native_launcher()
        elf = _retail_elf()
        disc = os.environ.get("OPENTHIEVIUS_SLY_DISC")
        missing = [name for name, value in (
            ("native 32-bit SDL launcher", launcher),
            ("retail Sly ELF", elf),
            ("retail Sly disc image", Path(disc) if disc else None),
        ) if value is None or not value.is_file()]
        if missing:
            self.skipTest("set OPENTHIEVIUS_NATIVE_LAUNCHER, OPENTHIEVIUS_SLY_ELF, and "
                           "OPENTHIEVIUS_SLY_DISC; unavailable: " + ", ".join(missing))

        launcher = Path(launcher)
        elf = Path(elf)
        disc = Path(disc)
        self.assertEqual(launcher.read_bytes()[:5], b"\x7fELF\x01",
                         "native launcher must be a 32-bit ELF, not an emulator")
        levels = [value.strip() for value in os.environ.get(
            "OPENTHIEVIUS_TEST_LEVELS", "0x0101,0x0200,0x0300").split(",") if value.strip()]
        self.assertTrue(levels, "OPENTHIEVIUS_TEST_LEVELS did not contain any level keys")
        output = ROOT / "build" / "port" / "native-e2e" / "levels"
        for key in levels:
            with self.subTest(level=key):
                level_output = output / key
                frames = level_output / "frames"
                frames.mkdir(parents=True, exist_ok=True)
                for stale in frames.glob("sly1-native-frame-*.ppm"):
                    stale.unlink()
                log_path = level_output / "native-e2e.log"
                environment = {
                    **os.environ,
                    "SDL_VIDEODRIVER": "offscreen",
                    "OPENRAC_STARTUP_TRACE": "1",
                    "OPENRAC_DEFAULT_LEVEL": key,
                    "OPENRAC_BOOT_LEVEL": key,
                    "OPENRAC_TEST_DRIVE_MENU": "1",
                    "OPENRAC_TEST_STICK_AFTER_GAMEPLAY": "1",
                    "OPENRAC_TRACE_TURN_HEADING": "1",
                    "OPENRAC_TEST_EXIT_AFTER_PRESENTS": "1800",
                    "OPENRAC_DUMP_GAMEPLAY_ONLY": "1",
                    "OPENRAC_TRACE_SLY_GL_COVERAGE": "1",
                    "OPENRAC_DUMP_NATIVE_FRAMES": "1",
                    "OPENRAC_DUMP_NATIVE_FRAME_DIR": str(frames),
                    "OPENRAC_DUMP_NATIVE_FRAME_MIN_BYTES": "1",
                    "OPENRAC_DUMP_NATIVE_FRAME_SKIP": "0",
                    "OPENRAC_DUMP_NATIVE_FRAME_STRIDE": "60",
                }
                if os.environ.get("OPENTHIEVIUS_TEST_PLAYER_MOVEMENT") == "1":
                    environment["OPENRAC_TEST_WAIT_FOR_LOCOMOTION"] = "1"
                started = monotonic()
                with log_path.open("wb") as log:
                    try:
                        result = subprocess.run(
                            [str(launcher), str(elf), str(disc), "--trace"], cwd=ROOT,
                            env=environment, stdout=log, stderr=subprocess.STDOUT,
                            timeout=120,
                        )
                    except subprocess.TimeoutExpired:
                        self.fail(f"level {key} exceeded 120 seconds; see {log_path}")
                elapsed = monotonic() - started
                transcript = log_path.read_text(errors="replace")
                self.assertEqual(result.returncode, 0, transcript[-12000:])
                self.assertFalse("native host32: missing compiled function" in transcript,
                                 f"game thread reached an unimplemented function; see {log_path}")
                self.assertIn("[menu-driver] gameplay reached", transcript)
                self.assertIn("[test-input] injected left stick", transcript)
                self.assertRegex(
                    transcript,
                    r"poll pad stick x bits 0x3f[0-9a-f]{6}",
                    f"retail PollPadInput did not decode the injected stick; see {log_path}",
                )
                player_stick_delivered = re.search(
                    r"\[native control state\].*?stick_x=0x(?:3f[0-9a-f]{6}|bf[0-9a-f]{6})",
                    transcript,
                ) is not None
                if os.environ.get("OPENTHIEVIUS_TEST_PLAYER_MOVEMENT") == "1":
                    self.assertTrue(player_stick_delivered, f"no player input; see {log_path}")
                    self.assertIn("[test-input] reversed left stick", transcript)
                    self.assertIn("[test-input] released left stick", transcript)
                    positions = {1: [], -1: []}
                    for line in transcript.splitlines():
                        if ("[native control state]" not in line or "routing=0x7" not in line
                                or not re.search(r"\bstate=(?:0|1|5) ", line)):
                            continue
                        match = re.search(r"stick_x=(0x[0-9a-f]+).*?position=(0x[0-9a-f]+),(0x[0-9a-f]+),(0x[0-9a-f]+)", line)
                        if not match:
                            continue
                        def as_float(bits):
                            return struct.unpack("<f", struct.pack("<I", int(bits, 16)))[0]
                        stick = as_float(match[1])
                        point = tuple(as_float(match[i]) for i in (2, 3, 4))
                        if abs(stick) > 0.9 and all(math.isfinite(v) for v in point):
                            positions[1 if stick > 0 else -1].append(point)
                    displacement = {}
                    for direction, points in positions.items():
                        steps = [(b[0] - a[0], b[1] - a[1])
                                 for a, b in zip(points, points[1:])
                                 if 0 < math.dist(a[:2], b[:2]) < 100]
                        continuous_distance = sum(math.hypot(*step) for step in steps)
                        self.assertGreater(continuous_distance, 10,
                                           f"no continuous movement for stick {direction}; see {log_path}")
                        displacement[direction] = tuple(sum(step[i] for step in steps)
                                                        for i in range(2))
                    forward, backward = displacement[1], displacement[-1]
                    dot = sum(a * b for a, b in zip(forward, backward))
                    self.assertLess(dot, 0,
                                    f"opposite stick inputs did not reverse travel; see {log_path}")
                    if os.environ.get("OPENTHIEVIUS_TEST_PLAYER_GROUNDED") == "1":
                        for sign in ("3f", "bf"):
                            self.assertIsNotNone(
                                re.search(rf"\[native player grounded\].*state=(?:0|1|5) .*stick_x=0x{sign}[0-9a-f]{{6}}",
                                          transcript),
                                f"no grounded locomotion for stick {sign}; see {log_path}",
                            )
                entry_queues = re.findall(
                    r"\[native control state\].*?entry_queue=(0x[0-9a-f]+|0+)",
                    transcript,
                )
                self.assertTrue(entry_queues,
                                f"ControlPlayer entry-queue state was not traced; see {log_path}")
                player_entry_queue_active = int(entry_queues[-1], 16) != 0
                frames_seen = [int(value) for value in re.findall(
                    r"game_frames=(\d+)", transcript)]
                self.assertTrue(frames_seen, "no native startup status; see " + str(log_path))
                self.assertGreater(max(frames_seen), 0,
                                   f"level {key} never advanced the game frame; see {log_path}")
                self.assertRegex(transcript, r"native host32: forcing level entry 0x[0-9a-fA-F]+")
                self.assertNotIn("native host32: level key not in catalog", transcript)
                world_coverage = [int(value) for value in re.findall(
                    r"\[native sly GL coverage\].*?visible_triangles=(\d+)",
                    transcript,
                )]
                self.assertTrue(world_coverage,
                                f"level {key} submitted no measurable world geometry; "
                                f"see {log_path}")
                visible_world_draws = sum(value > 0 for value in world_coverage)
                self.assertGreater(visible_world_draws, 0,
                                   f"level {key} has no world triangles in the camera; "
                                   f"see {log_path}")
                worlds = [int(value, 16) for value in re.findall(
                    r"\bworld=(0x[0-9a-fA-F]+)", transcript)]
                self.assertTrue(worlds and max(worlds) > 0,
                                f"level {key} never installed a world; see {log_path}")
                cd_reads = [int(value) for value in re.findall(r"cd_reads=(\d+)", transcript)]
                sectors = [int(value) for value in re.findall(r"sectors=(\d+)", transcript)]
                accepted_dma = [int(value) for value in re.findall(r"accepted=(\d+)", transcript)]
                self.assertTrue(cd_reads and max(cd_reads) > 6,
                                f"level {key} did not read its level resource; see {log_path}")
                self.assertTrue(sectors and max(sectors) > 2426,
                                f"level {key} disc sectors did not advance beyond the Paris boot; see {log_path}")
                self.assertTrue(accepted_dma and max(accepted_dma) > 0,
                                f"level {key} produced no graphics DMA; see {log_path}")
                captures = sorted(frames.glob("sly1-native-frame-*.ppm"))
                self.assertTrue(captures, f"level {key} produced no captures; see {log_path}")
                # The startup menu and previous world can render correctly even
                # when the requested level produces a black scene. The native
                # dumper latches gameplay state, so inspect its latest frame.
                width, height, rgb = _read_ppm(captures[-1])
                self.assertEqual((width, height), (960, 720),
                                 f"unexpected gameplay frame size: {captures[-1]}")
                visible_pixels = sum(
                    red > 8 or green > 8 or blue > 8
                    for red, green, blue in zip(rgb[0::3], rgb[1::3], rgb[2::3])
                )
                self.assertGreater(
                    visible_pixels, width * height // 100,
                    f"level {key} gameplay frame is black or nearly black: "
                    f"{visible_pixels} visible pixels in {captures[-1]}; see {log_path}",
                )
                print(f"native level E2E {key}: game_frames={max(frames_seen)}, "
                      f"cd_reads={max(cd_reads)}, accepted_dma={max(accepted_dma)}, "
                      f"captures={len(captures)}, "
                      f"visible_world_draws={visible_world_draws}/"
                      f"{len(world_coverage)}, gameplay_pixels={visible_pixels}, "
                      f"player_stick_delivered={player_stick_delivered}, "
                      f"entry_queue_active={player_entry_queue_active}, "
                      f"{elapsed:.1f}s; {level_output}")


def _native_launcher():
    configured = os.environ.get("OPENTHIEVIUS_NATIVE_LAUNCHER")
    if configured:
        return Path(configured).expanduser().resolve()
    matches = sorted((ROOT / "build" / "port").glob(
        "*/host32/sdl-launcher/sly1_native_sdl32"))
    return matches[-1] if matches else None


def _retail_elf():
    configured = os.environ.get("OPENTHIEVIUS_SLY_ELF")
    if configured:
        return Path(configured).expanduser().resolve()
    source = Path(os.environ.get("OPENTHIEVIUS_SOURCE_SLY1", ROOT.parent / "sly1-decomp"))
    candidate = source.expanduser() / "baserom" / "us" / "SCUS_971.98"
    return candidate.resolve() if candidate.is_file() else None


def _read_ppm(path):
    with path.open("rb") as image:
        header = image.readline().split()
        if len(header) != 4 or header[0] != b"P6" or header[3] != b"255":
            raise AssertionError(f"invalid PPM header in {path}")
        width, height = int(header[1]), int(header[2])
        rgb = image.read()
    if len(rgb) != width * height * 3:
        raise AssertionError(f"truncated PPM image: {path}")
    return width, height, rgb


if __name__ == "__main__":
    unittest.main()

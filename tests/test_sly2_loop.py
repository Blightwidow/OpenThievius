# SPDX-License-Identifier: AGPL-3.0-or-later
"""The unattended loop: reading a run's result (port/tools/sly2_loop.py) and deciding when to stop (port/tools/sly2_agent.py)."""
import array
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))
import sly2_agent  # noqa: E402
import sly2_loop  # noqa: E402

TRAPPED = """sly2: called a function that has no host code: HandleThing
sly2: the program died of signal 6
0   sly2                                0x0000000100000000 CrashBoundary + 120
1   libsystem_platform.dylib            0x0000000180000000 _sigtramp + 56
2   sly2                                0x0000000100000010 sly2_host_trap + 200
3   sly2                                0x0000000100000020 _Z8RemoveLoP2LO + 40
"""


class ParseStopTests(unittest.TestCase):
    def test_trap_names_the_missing_function(self):
        self.assertEqual(sly2_loop.parse_stop(134, TRAPPED, 30)["detail"], "HandleThing")

    def test_backtrace_keeps_only_game_frames(self):
        self.assertEqual(sly2_loop.parse_stop(134, TRAPPED, 30)["frames"], ["_Z8RemoveLoP2LO"])

    def test_timeout_is_a_hang(self):
        self.assertEqual(sly2_loop.parse_stop(None, "", 30)["kind"], "hang")


class MilestoneTests(unittest.TestCase):
    MILESTONES = [{"name": "a", "function": "StartupAll"}, {"name": "b", "function": "Missing"}, {"name": "c", "picture": 0.1}]

    def test_counts_leading_milestones_only(self):
        self.assertEqual(sly2_loop.furthest_milestone(self.MILESTONES, ["_Z10StartupAllv"], 1.0), 1)

    def test_console_compiler_suffix_counts_as_the_function(self):
        self.assertTrue(sly2_loop.names_function("OpenFrame__Fv", "OpenFrame"))

    def test_longer_name_is_another_function(self):
        self.assertFalse(sly2_loop.names_function("_Z13StartupAllNowv", "StartupAll"))

    def test_method_counts_as_the_function(self):
        self.assertTrue(sly2_loop.names_function("_ZN4CRef6DecrefEv", "Decref"))

    def test_picture_share_counts_lit_pixels(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.ppm"
            path.write_bytes(b"P6\n2 1\n255\n" + bytes([0, 0, 0, 200, 0, 0]))
            self.assertEqual(sly2_loop.picture_share(path), 0.5)


class SoundAndRunningTests(unittest.TestCase):
    def test_audio_peak_is_a_share_of_full_scale(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sound.wav"
            with wave.open(str(path), "wb") as sound:
                sound.setnchannels(1)
                sound.setsampwidth(2)
                sound.setframerate(48000)
                sound.writeframes(array.array("h", [0, -16384]).tobytes())
            self.assertEqual(sly2_loop.audio_peak(path), 0.5)

    def test_no_sound_file_is_silence(self):
        self.assertEqual(sly2_loop.audio_peak(Path("/nonexistent.wav")), 0.0)

    def test_silence_stops_at_the_sound_milestone(self):
        self.assertEqual(sly2_loop.furthest_milestone([{"name": "s", "audio": 0.02}], [], 1.0, audio=0.0), 0)

    def test_running_milestone_needs_every_run_to_last(self):
        self.assertEqual(sly2_loop.furthest_milestone([{"name": "r", "running": True}], [], 0.0, lasted=False), 0)


class WorseTests(unittest.TestCase):
    BEST = {"milestone": 3, "functions": 1000, "dropped": ["a.cpp"], "skipped_edits": []}

    def test_small_variation_is_not_worse(self):
        self.assertEqual(sly2_loop.worse(dict(self.BEST, functions=990), self.BEST), [])

    def test_newly_dropped_unit_is_worse(self):
        self.assertEqual(len(sly2_loop.worse(dict(self.BEST, dropped=["a.cpp", "b.cpp"]), self.BEST)), 1)

    def test_lower_milestone_is_worse(self):
        self.assertEqual(len(sly2_loop.worse(dict(self.BEST, milestone=2), self.BEST)), 1)


class LoopTests(unittest.TestCase):
    def run_loop(self, statuses, commits=False, **options):
        state = {"head": 0, "slept": 0}

        def step(number):
            state["head"] += 1 if commits else 0
            return statuses[min(number, len(statuses)) - 1]

        settings = dict(iterations=10, stall=3, failures=2, pause=1)
        settings.update(options)
        reason = sly2_agent.loop(step, lambda: state["head"], sleep=lambda _: state.update(slept=state["slept"] + 1),
                                 say=lambda _: None, **settings)
        return reason, state

    def test_stops_after_steps_without_commit(self):
        self.assertEqual(self.run_loop([0])[0], "3 steps without a commit")

    def test_waits_after_a_failed_step_then_gives_up(self):
        self.assertEqual(self.run_loop([1])[1]["slept"], 1)

    def test_commits_keep_it_going_to_the_limit(self):
        self.assertEqual(self.run_loop([0], commits=True)[0], "iteration limit")

    def test_stop_file_ends_it(self):
        self.assertEqual(self.run_loop([0], stopped=lambda: True)[0], "stop file")


class PushBlockTests(unittest.TestCase):
    def test_every_github_push_is_rewritten(self):
        env = sly2_agent.blocked_push_environment({})
        self.assertEqual(env["GIT_CONFIG_COUNT"], "3")


if __name__ == "__main__":
    unittest.main()

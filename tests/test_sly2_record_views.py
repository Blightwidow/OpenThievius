# SPDX-License-Identifier: AGPL-3.0-or-later
"""Records the game reads under two names have one layout on a host: the camera move of a scene and the sticks a turret aims with. When they
differ, every scene ends with the camera thrown behind the player, and a turret does not tilt. Needs a sly2-decomp checkout and clang++."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
sys.path.insert(0, str(ROOT / "port" / "tools"))
import sly2  # noqa: E402
import stage_sly2  # noqa: E402


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(shutil.which("clang++") and source_checkout(), "needs a sly2-decomp checkout and clang++")
class RecordViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST), sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        cls.staged = Path(stage_sly2.stage(source, Path(directory.name), classified)["staged_root"])

    def check(self, headers, *claims):
        program = "".join('#include "%s"\n' % header for header in headers) + "".join("static_assert(%s);\n" % claim for claim in claims)
        done = subprocess.run(["clang++", "-std=c++20", "-w", "-fsyntax-only", "-I", str(self.staged / "include"), "-I", str(HOST), "-x", "c++", "-"],
                              input=program, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[:3000])

    def test_the_camera_policy_finds_whether_the_scene_asks_for_a_reset(self):
        self.check(["sly2.h", "cplcy.h", "seqnode.h"],
                   "__builtin_offsetof(SEQNODE, field_0x90) - __builtin_offsetof(SEQNODE, apvCamPose) == __builtin_offsetof(CPSOURCE, field_0xC)")

    def test_a_turret_reads_the_sticks_of_the_controller(self):
        self.check(["sly2.h", "tank.h", "joy.h"],
                   "__builtin_offsetof(JOYSTICKVIEW, xLeft) == __builtin_offsetof(JOY, xLeft)",
                   "__builtin_offsetof(JOYSTICKVIEW, yLeft) == __builtin_offsetof(JOY, yLeft)",
                   "__builtin_offsetof(JOYSTICKVIEW, xRight) == __builtin_offsetof(JOY, field_0x20)")


if __name__ == "__main__":
    unittest.main()

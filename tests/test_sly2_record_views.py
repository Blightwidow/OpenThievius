# SPDX-License-Identifier: AGPL-3.0-or-later
"""Records the game reads under two names have one layout on a host: the camera move of a scene, the sticks a turret aims with and the values of
a script. When they differ, every scene ends with the camera thrown behind the player, a turret does not tilt, and a tank driven by a script
flies away. Needs a sly2-decomp checkout and clang++."""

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

    def run_unit(self, unit, body):
        """What a program that includes a unit of the game prints."""
        with tempfile.TemporaryDirectory() as directory:
            source, program = Path(directory) / "program.cpp", Path(directory) / "program"
            source.write_text('#include <stdio.h>\n#include "%s"\n#include "timedcall.h"\n%s' % (self.staged / "src" / unit, body))
            done = subprocess.run(["clang++", "-std=c++20", "-w", "-Wl,-undefined,dynamic_lookup" if sys.platform == "darwin" else "-Wl,--unresolved-symbols=ignore-all",
                                   "-I", str(self.staged / "include"), "-I", str(HOST), str(source), "-o", str(program)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[:3000])
            return subprocess.run([str(program)], capture_output=True, text=True, check=True).stdout.split()

    def test_a_script_takes_the_whole_part_of_a_number(self):
        self.assertEqual(self.run_unit("unsorted/fun_001236d8.cpp", """
            alignas(16) char room[2][sizeof(CRef)];
            int main() {
                CRef *result = (CRef *)room[0], *argument = (CRef *)room[1];
                argument->m_tagk = TAGK_F32; argument->m_tag.m_g = -3.75f;
                func_001236D8(result, nullptr, argument);
                printf("%d %d", result->m_tagk == TAGK_S32, result->m_tag.m_n);
            }"""), ["1", "-3"])

    def test_a_script_joins_the_flags_of_a_list(self):
        self.assertEqual(self.run_unit("unsorted/RefOpBitwiseOr.cpp", """
            alignas(16) char room[2][sizeof(CRef)], items[2][sizeof(CPair)];
            int main() {
                CRef *result = (CRef *)room[0], *argument = (CRef *)room[1];
                CPair *first = (CPair *)items[0], *second = (CPair *)items[1];
                first->ref.m_tagk = second->ref.m_tagk = TAGK_S32;
                first->ref.m_tag.m_n = 4; second->ref.m_tag.m_n = 1;
                first->next = second;
                argument->m_tagk = TAGK_Pair; argument->m_tag.m_ppair = first;
                RefOpBitwiseOr((char *)result, 0, (LINKEDSOURCE *)argument);
                printf("%d %d", result->m_tagk == TAGK_S32, result->m_tag.m_n);
            }"""), ["1", "5"])

    def test_a_queued_touch_keeps_the_whole_address_of_what_was_touched(self):
        self.assertEqual(self.run_unit("rodata/new_17dd70_2a5630.cpp", """
            template <typename Argument> int width(void (*)(SOHIT *, Argument)) { return sizeof(Argument) == sizeof(void *); }
            template <typename Argument> int width(void (SOHIT::*)(Argument)) { return sizeof(Argument) == sizeof(void *); }
            int main() { printf("%d %d", width(CallSohitSlot82), width(&SOHIT::Slot82)); }
        """), ["1", "1"])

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

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The host's crash boundary (port/sly2/host/trap.cpp): a program that dies of a fatal signal says so and leaves with 128 + the signal, so
macOS shows no "quit unexpectedly" dialog for a test run that finds a bug."""

import os
import shutil
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <string.h>
#include "trap.h"
int main(int, char **argv) {
    if (!strcmp(argv[1], "segv")) *(volatile int *)0 = 1;
    if (!strcmp(argv[1], "trap")) sly2_host_trap("missing");
    if (!strcmp(argv[1], "illegal")) __builtin_trap();
    return 0;
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class CrashBoundaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "program.cpp").write_text(PROGRAM)
        cls.binary = build / "program"
        done = subprocess.run(["clang++", "-std=c++20", "-w", "-I", str(HOST), str(build / "program.cpp"), str(HOST / "trap.cpp"), "-o", str(cls.binary)],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_program(self, scenario, environment=None):
        env = {key: value for key, value in os.environ.items() if key != "SLY2_HOST_CRASH_REPORT"}
        env.update(environment or {})
        return subprocess.run([str(self.binary), scenario], capture_output=True, text=True, env=env, timeout=20)

    def test_a_bad_pointer_leaves_with_the_signals_status_and_says_so(self):
        result = self.run_program("segv")
        self.assertEqual(result.returncode, 128 + signal.SIGSEGV)
        self.assertIn("died of signal %d" % signal.SIGSEGV, result.stderr)

    def test_a_trap_names_the_function_then_leaves_with_the_abort_status(self):
        result = self.run_program("trap")
        self.assertEqual(result.returncode, 128 + signal.SIGABRT)
        self.assertIn("called a function that has no host code: missing", result.stderr)

    def test_a_bad_instruction_is_caught_too(self):
        self.assertIn(self.run_program("illegal").returncode, (128 + signal.SIGILL, 128 + signal.SIGTRAP))

    def test_the_signals_are_left_alone_when_asked(self):
        self.assertEqual(self.run_program("segv", {"SLY2_HOST_CRASH_REPORT": "1"}).returncode, -signal.SIGSEGV)

    def test_a_program_that_does_not_crash_is_untouched(self):
        self.assertEqual(self.run_program("fine").returncode, 0)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The game's own printf core (sdk/fun_00235b08.c), built from the staged decompilation, fed by the host argument slots.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. A variadic wrapper takes its
arguments the way staging rewrites the game's own (SLY2_FORMAT_ARGUMENTS, port/sly2/host/varargs.cpp), hands the slots to the
game's formatter, and each result is compared with the host's snprintf.
"""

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

import link_report  # noqa: E402
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

UNITS = ["sdk/fun_00235b08.c", "unsorted/fun_00236820.c"]

PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#include "sly2_host_varargs.h"

typedef int (*PutCharacter)(void *, unsigned *, int);
extern "C" int func_00235B08(PutCharacter, void *, unsigned, const char *, char *);
extern "C" int func_00236820(char **, int *, int);
// the float formatter is not matched yet; the cases below use no floating point
extern "C" int func_00235930(PutCharacter, void *, unsigned *, double) { return 0; }

// the shape of the game's func_00236918: a sized, formatted write into a buffer
static int Format(char *target, int size, const char *format, ...) {
    char *arguments = SLY2_FORMAT_ARGUMENTS(format);
    char *cursor = target;
    return func_00235B08((PutCharacter)func_00236820, &cursor, size, format, arguments);
}

#define CASE(...) do { \
    char game[128], host[128]; memset(game, 'x', sizeof game); memset(host, 'x', sizeof host); \
    int gameCount = Format(game, sizeof game, __VA_ARGS__); \
    int hostCount = snprintf(host, sizeof host, __VA_ARGS__); \
    printf("%s | %s | %s\n", strcmp(game, host) == 0 && gameCount == hostCount ? "same" : "DIFFERENT", game, host); \
} while (0)

int main() {
    const char *text = "text";
    CASE("plain");
    CASE("%d|%5d|%-5d|%05d|%+d", 42, 42, 42, 42, 42);
    CASE("%d %d", -7, 2147483647);
    CASE("%u %x %X %o", 4000000000u, 255u, 255u, 8u);
    CASE("%s|%10s|%-10s|%.2s", text, text, text, text);
    CASE("%c%c", 'a', 'b');
    CASE("%.*s|%.*s", 2, text, 3, text);  // the game's core takes * for a precision, not a width
    CASE("%lld %llu", 1234567890123LL, 12345678901234ULL);
    CASE("100%% of %d", 3);
    CASE("%s=%d (%s)", "a", 1, "b");
    CASE("%d %d %d %d %d %d %d %d", 1, 2, 3, 4, 5, 6, 7, 8);
    CASE("%s %s %s %s %s %s %s %s", "a", "b", "c", "d", "e", "f", "g", "h");
    return 0;
}
"""


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang"),
                     "needs a sly2-decomp checkout and clang")
class PrintfGameCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST),
                                             sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        staged = Path(stage_sly2.stage(source, cls.build / "stage", classified)["staged_root"])
        mini = cls.build / "mini"
        (mini / "src").mkdir(parents=True)
        os.symlink(staged / "include", mini / "include")
        for unit in UNITS:
            (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(staged / "src" / unit, mini / "src" / unit)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        result = link_report.analyse(empty, mini, cls.build / "objects", set())
        assert not result["failed"], result["failed"]
        (cls.build / "program.cpp").write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(HOST / "include")]
        for step in (["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")],
                     ["clang++", "-std=c++20", "-w", "-c", *include, str(HOST / "varargs.cpp"), "-o", str(cls.build / "varargs.o")]):
            done = subprocess.run(step, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in (cls.build / "objects").rglob("*.o"))
        done = subprocess.run(["clang++", *objects, str(cls.build / "program.o"), str(cls.build / "varargs.o"),
                               "-o", str(cls.build / "printf_core")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def test_the_games_formatter_agrees_with_the_host_on_every_case(self):
        done = subprocess.run([str(self.build / "printf_core")], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 12)
        self.assertEqual([line for line in lines if not line.startswith("same")], [])


if __name__ == "__main__":
    unittest.main()

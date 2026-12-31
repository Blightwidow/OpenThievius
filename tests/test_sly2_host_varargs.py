# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host variable arguments (port/sly2/host/varargs.cpp, include/sly2_host_varargs.h)."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "sly2_host_varargs.h"

// the game's own way of reading a slot (sdk/_vformat.c): 8 bytes per argument
#define VA_ARG(arguments, type) (*(type *)((arguments += 8) - 8))

// a source file that declares its own va_list, as text/WriteTft_file.cpp does
// (under another name here: Linux's stdio.h has already declared the C library's)
#define va_list game_va_list
typedef char *va_list;

extern "C" void Format(const char *format, ...) {
    va_list arguments = (va_list)SLY2_FORMAT_ARGUMENTS(format);
    for (const char *cursor = format; *cursor; cursor++) {
        if (*cursor != '%') continue;
        cursor++;
        if (*cursor == '*') { printf("width %d ", VA_ARG(arguments, int)); cursor++; }
        if (*cursor == 'l' && cursor[1] == 'l') { cursor += 2; printf("ll %lld ", VA_ARG(arguments, long long)); continue; }
        switch (*cursor) {
            case 'd': printf("int %d ", VA_ARG(arguments, int)); break;
            case 'u': printf("unsigned %u ", VA_ARG(arguments, unsigned)); break;
            case 'c': printf("char %c ", VA_ARG(arguments, int)); break;
            case 's': printf("string %s ", VA_ARG(arguments, char *)); break;
            case 'f': printf("double %.3f ", VA_ARG(arguments, double)); break;
            case '%': break;
        }
    }
    printf("\n");
}

extern "C" void Pointers(void *first, ...) {
    char *arguments = SLY2_POINTER_ARGUMENTS(first);
    int count = 0;
    void *pointer = first;
    while (pointer != 0 && count < 6) {
        printf("%s ", *(char *)pointer == 'a' ? "a" : "b");
        count++;
        pointer = VA_ARG(arguments, void *);
    }
    printf("count %d\n", count);
}

extern "C" void Nested(const char *format, ...) {
    char *outer = SLY2_FORMAT_ARGUMENTS(format);
    Format("%d", 99);  // takes the next ring entry and leaves the outer slots alone
    printf("outer %d\n", *(int *)outer);
}

int main(int, char **argv) {
    const char *scenario = argv[1];
    if (!strcmp(scenario, "mixed")) Format("a%db%sc%fd%c%u%%", -5, "text", 2.5, 'x', 4000000000u);
    else if (!strcmp(scenario, "star")) Format("%*d|%d", 7, 42, 8);
    else if (!strcmp(scenario, "long_long")) Format("%lld %d", 1234567890123LL, 6);
    else if (!strcmp(scenario, "none")) Format("no arguments %%");
    else if (!strcmp(scenario, "pointers")) { char a = 'a', b = 'b'; Pointers(&a, &b, &a, (void *)0); }
    else if (!strcmp(scenario, "nested")) Nested("%d", 7);
    return 0;
}
"""

EXPECTED = {
    "mixed": "int -5 string text double 2.500 char x unsigned 4000000000",
    "star": "width 7 int 42 int 8",
    "long_long": "ll 1234567890123 int 6",
    "none": "",
    "pointers": "a b a count 3",
    "nested": "int 99 \nouter 7",
}


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class VarargsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        (cls.build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-Wno-everything", "-I", str(HOST / "include"), str(cls.build / "program.cpp"),
                   str(HOST / "varargs.cpp"), "-o", str(cls.build / "program")]
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr[:2000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        result = subprocess.run([str(self.build / "program"), name], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip("\n") if name == "nested" else result.stdout.strip()

    def test_a_format_gives_each_argument_its_own_slot_by_type(self):
        self.assertEqual(self.run_scenario("mixed"), EXPECTED["mixed"])

    def test_a_star_width_takes_a_slot(self):
        self.assertEqual(self.run_scenario("star"), EXPECTED["star"])

    def test_a_long_long_fills_one_slot(self):
        self.assertEqual(self.run_scenario("long_long"), EXPECTED["long_long"])

    def test_a_format_without_arguments_needs_no_slot(self):
        self.assertEqual(self.run_scenario("none"), EXPECTED["none"])

    def test_pointer_slots_follow_one_another_until_the_end_marker(self):
        self.assertEqual(self.run_scenario("pointers"), EXPECTED["pointers"])

    def test_a_nested_call_leaves_the_outer_slots_alone(self):
        self.assertEqual(self.run_scenario("nested"), EXPECTED["nested"])


if __name__ == "__main__":
    unittest.main()

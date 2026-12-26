# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two forms of a function that returns a script value (port/tools/result_conventions.py), and the names of unnamed data types."""

import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "port" / "tools"))

import result_conventions  # noqa: E402
import stage_sly2  # noqa: E402

BY_VALUE_DEFINITION = 'extern "C" CRef Read(int first, int second)\n{\n    return CRef();\n}\n'
BY_ADDRESS_DEFINITION = 'extern "C" CRef *Read(CRef *result, int first)\n{\n    return result;\n}\n'

PROGRAM = """#include <stdio.h>
struct CRef { int tag; long payload; long more; };
extern "C" CRef Make(int first, int second) { CRef made = {first, second, 7}; return made; }
extern "C" CRef *Fill(CRef *result, int first, int second) { result->tag = second; result->payload = first; result->more = 9; return result; }
extern "C" CRef *MakeByAddress(CRef *, int, int);
extern "C" CRef FillByValue(int, int);
int main()
{
    CRef made;
    CRef *returned = MakeByAddress(&made, 3, 4);
    CRef filled = FillByValue(5, 6);
    printf("%d %d %ld %ld %d %ld %ld", returned == &made, made.tag, made.payload, made.more, filled.tag, filled.payload, filled.more);
}
"""


class ResultConventionsTest(unittest.TestCase):
    def test_caller_that_passes_the_address_uses_the_other_form(self):
        caller = 'extern "C" CRef *Read(CRef *, int, int);\nvoid Use(CRef *result) { Read(result, 1, 2); }\n'
        changed, _, _ = result_conventions.join_conventions({"read.cpp": BY_VALUE_DEFINITION, "use.cpp": caller})
        self.assertIn("ReadByAddress(result, 1, 2);", changed["use.cpp"])

    def test_caller_that_takes_a_value_uses_the_other_form(self):
        caller = 'extern "C" CRef Read(int);\nvoid Use() { CRef value = Read(1); }\n'
        changed, _, _ = result_conventions.join_conventions({"read.cpp": BY_ADDRESS_DEFINITION, "use.cpp": caller})
        self.assertIn("ReadByValue(1);", changed["use.cpp"])

    def test_caller_that_agrees_is_left_alone(self):
        caller = 'extern "C" CRef Read(int, int);\nvoid Use() { CRef value = Read(1, 2); }\n'
        changed, unit, _ = result_conventions.join_conventions({"read.cpp": BY_VALUE_DEFINITION, "use.cpp": caller})
        self.assertEqual((changed, unit), ({}, None))

    def test_table_of_functions_called_by_value_names_that_form(self):
        table = 'extern "C" void Read();\nvoid *table[1] = {(void *)Read};\n'
        changed, _, _ = result_conventions.join_conventions({"read.cpp": BY_ADDRESS_DEFINITION, "table.cpp": table}, ("table.cpp",))
        self.assertIn("{(void *)ReadByValue}", changed["table.cpp"])

    def test_generated_unit_moves_the_arguments_and_the_result(self):
        compiler = shutil.which("clang++")
        if compiler is None or platform.machine() not in ("arm64", "aarch64", "x86_64"):
            self.skipTest("needs clang++ on arm64 or x86-64")
        thunks = result_conventions.UNIT_HEAD + 'SLY2_BY_ADDRESS("Make");\nSLY2_BY_VALUE("Fill");\n'
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "program.cpp").write_text(PROGRAM)
            (folder / "thunks.cpp").write_text(thunks)
            subprocess.run([compiler, "-O1", "-w", "-o", folder / "program", folder / "program.cpp", folder / "thunks.cpp"], check=True)
            output = subprocess.run([folder / "program"], capture_output=True, text=True, check=True).stdout
        self.assertEqual(output, "1 3 4 7 6 5 9")


class NamedDataTypesTest(unittest.TestCase):
    def test_global_of_an_unnamed_type_gets_a_named_one(self):
        named, _ = stage_sly2.named_data_types("extern const struct {\n    int first;\n} D_002C49D4 = {1};\n")
        self.assertIn("struct sly2_host_type_D_002C49D4 {", named)


if __name__ == "__main__":
    unittest.main()

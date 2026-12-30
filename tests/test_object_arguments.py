# SPDX-License-Identifier: AGPL-3.0-or-later
"""The variables a script binding receives its object arguments in (port/tools/object_arguments.py)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "port" / "tools"))

import object_arguments  # noqa: E402

BINDING = """CRef RefCallAttach(BASIC *object, int count, CRef *args)
{
%s
    RefSetArgsFromSplice(2, args, %s, &first, &second);
    Attach(object, first, second);
}
"""


def widened(declarations, types="&types", **others):
    texts = {"binding.cpp": BINDING % (declarations, types), **others}
    return object_arguments.widen_objects(texts)


class ObjectArgumentsTest(unittest.TestCase):
    def test_object_in_a_local_table_is_widened(self):
        changed, _ = widened("    int types[2] = {0x15, 0x2002};\n    int first;\n    int second;", "types")
        self.assertIn("    int first;\n    __INTPTR_TYPE__ second;", changed["binding.cpp"])

    def test_table_of_the_program_is_found_under_its_other_prefix(self):
        table = "extern const unsigned int D_002A3A68[2] = {21, 0x2030};"
        changed, _ = widened("    B8 types;\n    int first;\n    int second;\n    types = RO_002A3A68;", **{"data.cpp": table})
        self.assertIn("__INTPTR_TYPE__ second;", changed["binding.cpp"])

    def test_words_written_as_text_are_read(self):
        self.assertEqual(object_arguments.table_words('"0 ", 0x2002, "\\012"'), [0x2030, 0x2002, 10])

    def test_table_written_as_a_structure_is_read(self):
        table = 'extern const struct {\n    char m0[4];\n    unsigned int m1[1];\n} D_002A3AE0 = {\n    "0 ",\n    {0x100c}\n};'
        changed, _ = widened("    PAIR types = RO_002A3AE0;\n    int first;\n    int second;", **{"data.cpp": table})
        self.assertIn("    __INTPTR_TYPE__ first;\n    int second;", changed["binding.cpp"])

    def test_table_stored_word_by_word_is_read(self):
        changed, _ = widened("    PAIR types;\n    types.v[1] = 0x2002;\n    int first;\n    int second;")
        self.assertIn("    int first;\n    __INTPTR_TYPE__ second;", changed["binding.cpp"])

    def test_shared_declaration_is_split(self):
        changed, _ = widened("    int types[2] = {0x2002, 6};\n    int first, second;", "types")
        self.assertIn("    __INTPTR_TYPE__ first; int second;", changed["binding.cpp"])

    def test_enumerations_and_values_keep_their_word(self):
        changed, _ = widened("    int types[2] = {0x1010, 0xA000};\n    int first;\n    int second;", "types")
        self.assertEqual(changed, {})

    def test_pointer_variable_is_left_alone(self):
        changed, _ = widened("    int types[2] = {6, 0x2002};\n    int first;\n    LO *second;", "types")
        self.assertEqual(changed, {})

    def test_function_that_receives_the_object_is_widened(self):
        definition = "void Attach(BASIC *object, int kind, int parent)\n{\n}\n"
        changed, _ = widened("    int types[2] = {6, 0x2002};\n    int first;\n    int second;", "types", **{"attach.cpp": definition})
        self.assertIn("Attach(BASIC *object, int kind, __INTPTR_TYPE__ parent)", changed["attach.cpp"])

    def test_function_called_with_a_cast_object_is_widened(self):
        binding = BINDING.replace("Attach(object", "Attach((LO *)object") % ("    int types[2] = {6, 0x2002};\n    int first;\n    int second;", "types")
        definition = "void Attach(LO *object, int kind, int parent)\n{\n}\n"
        changed, _ = object_arguments.widen_objects({"binding.cpp": binding, "attach.cpp": definition})
        self.assertIn("Attach(LO *object, int kind, __INTPTR_TYPE__ parent)", changed["attach.cpp"])


if __name__ == "__main__":
    unittest.main()

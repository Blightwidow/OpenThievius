# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the pass that widens the 32-bit words that hold addresses (port/tools/pointer_words.py)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))
import pointer_words  # noqa: E402

DEFINITION = 'extern "C" void Reset(GUARD *pguard, int count)\n{\n}\n'


def widen(text, *others, headers=()):
    sources = {"unit.cpp": text}
    sources.update({"other%d.cpp" % index: other for index, other in enumerate(others)})
    changed, _ = pointer_words.widen_tree(sources, {"header%d.h" % index: header for index, header in enumerate(headers)})
    return changed.get("unit.cpp", text)


class PointerWordsTest(unittest.TestCase):
    def test_a_declaration_follows_the_definition(self):
        self.assertEqual(widen('extern "C" void Reset(int, int);\n', DEFINITION), 'extern "C" void Reset(__INTPTR_TYPE__, int);\n')

    def test_the_cast_that_feeds_an_address_is_widened(self):
        text = widen('extern "C" void Reset(int, int);\nvoid f(GUARD *p)\n{\n    Reset((int)p, (int)1.5f);\n}\n', DEFINITION)
        self.assertIn("Reset((__INTPTR_TYPE__)p, (int)1.5f);", text)

    def test_a_parameter_handed_to_an_address_is_one(self):
        text = widen('extern "C" void Reset(int, int);\nextern "C" void f(int guard, int count)\n{\n    Reset(guard + 0x10, count);\n}\n', DEFINITION)
        self.assertIn("void f(__INTPTR_TYPE__ guard, int count)", text)

    def test_the_callers_of_a_widened_parameter_follow(self):
        middle = 'extern "C" void Reset(int, int);\nextern "C" void Middle(int guard)\n{\n    Reset(guard, 1);\n}\n'
        text = widen('extern "C" void Middle(s32);\n', middle, DEFINITION)
        self.assertEqual(text, 'extern "C" void Middle(__INTPTR_TYPE__);\n')

    def test_a_parameter_cast_to_a_pointer_is_an_address(self):
        text = widen('void f(u32 object)\n{\n    *(int *)(object + 4) = 0;\n}\n')
        self.assertIn("void f(__UINTPTR_TYPE__ object)", text)

    def test_a_variable_set_from_an_address_result_is_widened(self):
        text = widen('extern "C" int Find(int);\nvoid f(void)\n{\n    int found;\n    found = Find(3);\n}\n', 'extern "C" LO *Find(int oid)\n{\n    return 0;\n}\n')
        self.assertIn('extern "C" __INTPTR_TYPE__ Find(int);', text)
        self.assertIn("__INTPTR_TYPE__ found;", text)

    def test_a_pointer_that_passes_through_a_word_keeps_its_width(self):
        self.assertIn("(char *)((__INTPTR_TYPE__)p + 4)", widen("char *f(char *p)\n{\n    return (char *)((int)p + 4);\n}\n"))

    def test_a_function_a_suffix_tells_apart_is_the_same_function(self):
        self.assertEqual(widen('extern "C" void Reset_20D178(int, int);\n', DEFINITION), 'extern "C" void Reset_20D178(__INTPTR_TYPE__, int);\n')

    def assert_untouched(self, text, *others):
        self.assertEqual(widen(text, *others), text)

    def test_a_word_the_definition_only_counts_with_stays_a_word(self):
        self.assert_untouched('extern "C" int Twice(int count)\n{\n    return count * 2;\n}\n', 'extern "C" int Twice(void *);\n')

    def test_an_index_added_to_a_pointer_stays_a_word(self):
        self.assert_untouched("int f(char *p, int index)\n{\n    return *(int *)(index * 4 + p);\n}\n")

    def test_a_variable_whose_address_is_taken_keeps_its_size(self):
        self.assert_untouched('extern "C" void Fill(int *);\nvoid f(void)\n{\n    int value;\n    Fill(&value);\n    *(int *)value = 0;\n}\n')

    def test_two_functions_of_one_name_are_left_alone(self):
        self.assert_untouched("void Reset(int);\n", "void Reset(GUARD *p)\n{\n}\n", "void Reset(int n)\n{\n}\n")

    def test_a_comment_is_no_declaration(self):
        self.assert_untouched("/*\nvoid Reset(int, int);\n*/\n", DEFINITION)


if __name__ == "__main__":
    unittest.main()

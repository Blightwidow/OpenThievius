# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the pass that writes out the arguments handed on in registers (port/tools/forwarded_arguments.py)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))
import forwarded_arguments  # noqa: E402

LOADER = 'extern "C" void LoadCurve(CRV *pcrv, void *pbis)\n{\n}\n'


def complete(text, others=(LOADER,), headers=()):
    texts = {"unit.cpp": text}
    texts.update({"other%d.cpp" % index: other for index, other in enumerate(others)})
    changed, _ = forwarded_arguments.complete_tree(texts, list(headers))
    return changed.get("unit.cpp", text)


class ForwardedArgumentsTest(unittest.TestCase):
    def test_a_wrapper_passes_its_own_parameters_on(self):
        text = complete('extern "C" {\nvoid LoadCurve(); /* extern */\n\nvoid LoadRail(RAIL *prail, void *pbis) {\n    LoadCurve();\n    prail->state = 1;\n}\n}\n')
        self.assertIn("LoadCurve(prail, pbis);", text)
        self.assertIn("void LoadCurve(RAIL *, void *);", text)

    def test_a_wrapper_that_declares_too_few_parameters_gains_the_rest(self):
        text = complete('extern "C" void LoadCurve(void *);\n\nextern "C" void LoadObstacle(OBSTACLE *pobstacle)\n{\n    LoadCurve(pobstacle);\n}\n')
        self.assertIn("LoadObstacle(OBSTACLE *pobstacle, void *hostArgument1)", text)
        self.assertIn("LoadCurve(pobstacle, hostArgument1);", text)

    def test_a_widened_wrapper_is_completed_in_its_own_callers(self):
        wrapper = 'extern "C" void LoadCurve(void *);\n\nextern "C" void LoadObstacle(void *pobstacle)\n{\n    LoadCurve(pobstacle);\n}\n'
        text = complete('extern "C" void LoadObstacle(void *);\nextern "C" void LoadGroup(void *pgroup)\n{\n    LoadObstacle(pgroup);\n}\n', (LOADER, wrapper))
        self.assertIn("LoadObstacle(pgroup, hostArgument1);", text)

    def test_an_object_named_as_a_word_becomes_an_address(self):
        text = complete('extern "C" {\nvoid Remove();\n\nvoid RemoveTarget(s32 arg0) {\n    Remove();\n}\n}\n', ('extern "C" void Remove(LO *plo)\n{\n}\n',))
        self.assertIn("void RemoveTarget(sptr arg0)", text)
        self.assertIn("void Remove(sptr);", text)

    def test_a_quadword_is_handed_on_like_an_address(self):
        text = complete('extern "C" {\nvoid TranslateStep(JT *pjt);\n\nvoid TranslateJt(JT *pjt) {\n    TranslateStep(pjt);\n    pjt->state = 0;\n}\n}\n',
                        ('extern "C" void TranslateStep(STEP *pstep, QW pos)\n{\n}\n',))
        self.assertIn("void TranslateJt(JT *pjt, QW hostArgument1)", text)
        self.assertIn("TranslateStep(pjt, hostArgument1);", text)

    def assert_untouched(self, text, **options):
        self.assertEqual(complete(text, **options), text)

    def test_a_call_after_another_call_is_left_alone(self):
        self.assert_untouched('extern "C" void LoadCurve();\nextern "C" void f(void *a, void *b)\n{\n    Other(b);\n    LoadCurve();\n}\n')

    def test_a_call_that_passes_something_else_is_left_alone(self):
        self.assert_untouched('extern "C" void LoadCurve(void *);\nextern "C" void f(OBJ *a, void *b)\n{\n    LoadCurve(a->pcrv);\n}\n')

    def test_a_function_whose_name_carries_its_types_does_not_gain_parameters(self):
        self.assert_untouched('extern "C" void LoadCurve(void *);\nvoid f(void *a)\n{\n    LoadCurve(a);\n}\n')

    def test_a_missing_float_is_left_alone(self):
        self.assert_untouched('extern "C" void Step(void *);\nextern "C" void f(void *a, float b)\n{\n    Step(a);\n}\n',
                              others=('extern "C" void Step(void *a, float b)\n{\n}\n',))

    def test_a_function_a_header_declares_is_left_alone(self):
        self.assert_untouched('extern "C" void LoadCurve(void *);\nextern "C" void f(void *a, void *b)\n{\n    LoadCurve(a);\n}\n',
                              headers=('void LoadCurve(void *);\n',))


if __name__ == "__main__":
    unittest.main()

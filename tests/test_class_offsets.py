# SPDX-License-Identifier: AGPL-3.0-or-later
"""The members of a class, by the retail offsets its header annotates (annotated_structs in port/tools/stage_sly2.py)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "port" / "tools"))

import stage_sly2  # noqa: E402

SHARED_MEMBERS = """#define MOUNT_FIELDS \\
    /* 0x1C0 */ s32 state; \\
    /* 0x230 */ s32 count;    /* at most four (0x1800A0; a note that runs
       over the end of a line) */ \\
    /* 0x294 */ struct LO *attached;

struct MOUNT : SOHIT {
    MOUNT_FIELDS
};
"""


class AnnotatedStructs(unittest.TestCase):
    def test_members_kept_in_a_macro_are_the_class_s(self):
        self.assertEqual(stage_sly2.annotated_structs(SHARED_MEMBERS),
                         [("MOUNT", "SOHIT", [(0x1C0, "state", "s32"), (0x230, "count", "s32"), (0x294, "attached", None)])])

    def test_macro_without_members_is_left_alone(self):
        text = "#define LIMIT 4\nstruct A : LO {\n    /* 0x50 */ s32 first;\n};\n"
        self.assertEqual(stage_sly2.with_member_macros(text), text)

    def test_class_of_two_bases_leads_to_the_first(self):
        self.assertEqual(stage_sly2.annotated_structs("struct TGTLO : TGTXFM, TARGET { };\n"), [("TGTLO", "TGTXFM", [])])


if __name__ == "__main__":
    unittest.main()

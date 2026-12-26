# SPDX-License-Identifier: AGPL-3.0-or-later
"""The views staged Sly 2 units declare for themselves take the host layout of their class (port/tools/unit_views.py)."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import jt_parts  # noqa: E402
import stage_sly2  # noqa: E402
import unit_views  # noqa: E402

THING = """struct THING {
    virtual void Update();
    /* 0x0 */ void *owner;
    /* 0x4 */ s32 state;
    union {
        s32 word;
        void *entry;
    };
    u8 unknown_0x10[0x8];
    /* 0x18 */ u64 flags;
    /* 0x20 */ f32 time;
};
SLY2_OFFSET_CHECK(THING, entry, 0x8);
"""
DATA = "void *D_00000010[%d] = {%s};\n" % (62, ", ".join(["0, (void *)InitThing"] * 31))
UNIT = """#include "sly2.h"
struct View { u8 unknown_0x0[0x8]; int link; u8 unknown_0xC[0xC]; s64 bits; f32 seconds; };
extern "C" void InitThing(View *self) {
    self->seconds = 1.0f;
}
"""


class FunctionClasses(unittest.TestCase):
    BASES = {"LEFT": "BASE", "RIGHT": "BASE", "BASE": None}

    def test_a_function_two_classes_share_belongs_to_their_base(self):
        classes = unit_views.function_classes({"A": ["f"], "B": ["f"]}, {"A": "LEFT", "B": "RIGHT"}, self.BASES)
        self.assertEqual(classes, {"f": "BASE"})

    def test_a_function_of_a_table_without_a_class_is_left_out(self):
        self.assertEqual(unit_views.function_classes({"A": ["f"], "B": ["f"]}, {"A": "LEFT"}, self.BASES), {})


@unittest.skipUnless(shutil.which("clang"), "needs clang")
class UnitViews(unittest.TestCase):
    def lay_out(self, unit):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        staged = Path(directory.name)
        (staged / "include").mkdir()
        (staged / "src" / "data").mkdir(parents=True)
        (staged / "include" / "sly2.h").write_text(
            "typedef unsigned char u8;\ntypedef int s32;\ntypedef float f32;\ntypedef long s64;\ntypedef unsigned long u64;\n"
            "#define SLY2_OFFSET_CHECK(type, field, offset)\n")
        (staged / "include" / "thing.h").write_text(THING)
        (staged / "src" / "data" / "tables.cpp").write_text(DATA)
        (staged / "src" / "init.cpp").write_text(unit)
        result = unit_views.lay_out_unit_views(staged, "clang", "{D_00000010, &g_offsets_THING}", {"THING": "thing.h"}, stage_sly2.cplusplus_view)
        self.text = (staged / "src" / "init.cpp").read_text()
        layouts = jt_parts.Layouts(staged, "clang")
        return result, layouts.layout("thing.h", "THING").members, layouts.layout("init.cpp", "View").members

    def test_a_field_is_where_the_class_has_the_member(self):
        _, thing, view = self.lay_out(UNIT)
        self.assertEqual((view["link"], view["bits"], view["seconds"]), (thing["entry"], thing["flags"], thing["time"]))

    def test_the_view_is_reported_with_its_class(self):
        result, _, _ = self.lay_out(UNIT)
        self.assertEqual(result, ([("init.cpp", "View", "THING")], []))

    def test_a_word_that_may_be_an_address_is_read_whole(self):
        self.lay_out(UNIT)
        self.assertRegex(self.text, r"__INTPTR_TYPE__ link;")

    def test_a_field_the_class_does_not_name_leaves_the_view(self):
        unit = UNIT.replace("f32 seconds;", "int unnamed[3]; f32 seconds;")
        (changed, left), _, _ = self.lay_out(unit)
        self.assertEqual((changed, len(left), self.text), ([], 1, unit))

    def test_storage_without_a_field_is_left(self):
        (changed, _), _, _ = self.lay_out(UNIT + "struct THING_140000 { u8 unknown_0x0[0x30]; };\n")
        self.assertEqual([struct for _, struct, _ in changed], ["View"])

    def test_a_struct_named_after_the_class_follows_it(self):
        (changed, _), _, _ = self.lay_out(UNIT + "struct THING_140000 { u8 unknown_0x0[0x20]; f32 seconds; };\n")
        self.assertIn(("init.cpp", "THING_140000", "THING"), changed)

    def test_a_view_with_functions_is_left(self):
        (changed, _), _, _ = self.lay_out(UNIT + "struct THINGVIEW { u8 unknown_0x0[0x20]; f32 seconds; THINGVIEW(int); };\n")
        self.assertEqual([struct for _, struct, _ in changed], ["View"])

    def test_a_padding_that_contradicts_its_name_leaves_the_view(self):
        (changed, left), _, _ = self.lay_out(UNIT.replace("unknown_0x0[0x8]", "unknown_0x0[0x4]"))
        self.assertEqual((changed, len(left)), ([], 1))


if __name__ == "__main__":
    unittest.main()

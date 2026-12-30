# SPDX-License-Identifier: AGPL-3.0-or-later
"""The C views of the staged headers take the host layout of the C++ class (port/tools/c_views.py)."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import c_views  # noqa: E402
import stage_sly2  # noqa: E402

THING = """#ifdef __cplusplus
struct BASE {
    virtual void Update();
    /* 0x4 */ void *owner;
};
struct THING : BASE {
#else
struct THING {
    u8 unknown_0x0[0x8];
#endif
    /* 0x8 */ s32 state;
    /* 0xC */ struct THING *next;
};
"""
THING_VIEW = """#ifndef __cplusplus
struct THINGVIEW {
    /* 0x0 */ const void *vt;
    /* 0x8 */ s32 state;
};
#endif
"""


@unittest.skipUnless(shutil.which("clang"), "needs clang")
class CViews(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.staged = Path(directory.name)
        self.include = self.staged / "include"
        self.include.mkdir()
        (self.staged / "src").mkdir()
        (self.include / "sly2.h").write_text("typedef unsigned char u8;\ntypedef int s32;\n")
        (self.include / "thing.h").write_text(THING)
        (self.include / "thingview.h").write_text(THING_VIEW)
        (self.staged / "src" / "use.c").write_text('#include "sly2.h"\n#include "thing.h"\n')

    def align(self):
        return c_views.align_c_views(self.staged, "clang", stage_sly2.cplusplus_view)

    def offsets(self, header, struct, language="c"):
        return c_views.dump_layouts("clang", self.include, self.staged / "src", header, language)[struct]

    def test_the_c_view_differs_before(self):
        self.assertNotEqual(self.offsets("thing.h", "THING").members["state"], self.offsets("thing.h", "THING", "c++").members["state"])

    def test_the_fields_and_the_size_follow_the_class(self):
        self.align()
        view, layout = self.offsets("thing.h", "THING"), self.offsets("thing.h", "THING", "c++")
        self.assertEqual((view.size, view.members["state"], view.members["next"]), (layout.size, layout.members["state"], layout.members["next"]))

    def test_a_view_of_another_name_follows_its_class_and_has_the_vtable_first(self):
        self.align()
        view, layout = self.offsets("thingview.h", "THINGVIEW"), self.offsets("thing.h", "THING", "c++")
        self.assertEqual((view.members["vt"], view.members["state"]), (0, layout.members["state"]))

    def test_the_class_itself_is_left_as_it_is(self):
        before = self.offsets("thing.h", "THING", "c++")
        self.align()
        self.assertEqual(self.offsets("thing.h", "THING", "c++"), before)

    def test_a_second_pass_changes_nothing(self):
        self.align()
        self.assertEqual(self.align(), {})

    def test_an_alignment_after_the_body_counts(self):
        (self.include / "wide.h").write_text("struct WIDE { s32 word; } __attribute__((aligned(16)));\nstruct HOLDER { s32 first; struct WIDE wide; };\n")
        self.assertEqual(self.offsets("wide.h", "HOLDER").members["wide"], 16)

    def test_a_member_hides_one_of_the_same_name_in_the_base(self):
        (self.include / "policy.h").write_text(THING.replace("BASE", "POLICY").replace("THING", "CAMERA").replace("*owner", "*state"))
        self.align()
        self.assertEqual(self.offsets("policy.h", "CAMERA").members["state"], 16)

    def test_c_code_uses_the_view(self):
        self.align()
        (self.staged / "src" / "use.c").write_text('#include "sly2.h"\n#include "thing.h"\ns32 State(struct THING *thing) { return thing->next->state; }\n')
        done = subprocess.run(["clang", "-fsyntax-only", "-x", "c", "-std=gnu89", "-I", str(self.include), str(self.staged / "src" / "use.c")],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


class ClassMap(unittest.TestCase):
    BASES = {"EXPLS": "XFM", "EMITTER": "XFM"}
    SOURCES = "void Init(XFM *p) {}\nvoid Explode(EXPLS *p) {}\nvoid Load(EMITTER *p) {}\n"

    def refined(self, tables):
        mapping = {"D_1": "XFM"}
        parameters = stage_sly2.first_parameters(self.SOURCES, {"XFM", "EXPLS", "EMITTER"})
        stage_sly2.refine_class_map(mapping, tables, parameters, self.BASES)
        return mapping["D_1"]

    def test_a_method_of_this_table_alone_names_the_class(self):
        self.assertEqual(self.refined({"D_1": ["Init", "Explode"], "D_2": ["Init"]}), "EXPLS")

    def test_a_shared_method_does_not(self):
        self.assertEqual(self.refined({"D_1": ["Init", "Load"], "D_2": ["Load"]}), "XFM")

    def test_two_unrelated_classes_decide_nothing(self):
        self.assertEqual(self.refined({"D_1": ["Explode", "Load"]}), "XFM")

    INSTALL = "void New%s(void) { %s *object = Allocate(); sly2_host_set_vptr_sized(object, (void *const *)g_vtableHandle, 16); }\n"

    def installed(self, *classes):
        return stage_sly2.installed_classes([self.INSTALL % (name, name) for name in classes], {"XFM", "EXPLS"})

    def test_the_object_a_table_is_put_on_names_its_class(self):
        self.assertEqual(self.installed("EXPLS"), {"g_vtableHandle": "EXPLS"})

    def test_a_table_put_on_two_classes_names_none(self):
        self.assertEqual(self.installed("EXPLS", "XFM"), {})


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The parts of the staged Sly 2 player take the host layout of their own structs (port/tools/jt_parts.py)."""
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "port" / "tools"))
import jt_parts  # noqa: E402

PART = """#include "sly2.h"
struct PART {
    /* 0x0 */ struct JT *pjt;
    /* 0x4 */ s32 state;
    /* 0x8 */ void *apaseg[2];
    u8 unknown_0x10[0x4];
    /* 0x14 */ f32 speed;
};
"""
PLAYER = """#include "sly2.h"
struct JT {
    /* 0x0 */ s32 before;
    /* 0x4 */ s32 owner; /* the part's first word */
    /* 0x8 */ s32 statePart;
    u8 unknown_0xC[0xC];
    /* 0x18 */ f32 speedPart;
    /* 0x1C */ s32 after;
    void *PvPart() { return (char *)this + 0x4; }
};
"""
OUTER = """#include "sly2.h"
struct ENTRY {
    /* 0x0 */ f32 weight;
    /* 0x4 */ void *paseg __attribute__((packed));
    /* 0x8 */ void *pcrv;
};
struct INNER {
    /* 0x0 */ s32 state;
    /* 0x4 */ struct ENTRY aentry[2];
};
struct OUTER {
    /* 0x0 */ s32 kind;
    /* 0x4 */ struct INNER inner;
};
"""
VIEW = """#include "sly2.h"
struct VIEW {
    /* 0xC */ int second;
    /* 0x14 */ f32 speed;
};
"""


class OffsetMaps(unittest.TestCase):
    def setUp(self):
        self.places = jt_parts.OffsetMap({0x0: (0, True), 0x4: (8, False), 0x8: (16, True), 0x10: (24, False)}, 40)

    def test_a_member_is_at_its_own_place(self):
        self.assertEqual(self.places.place(0x4), 8)

    def test_a_word_after_the_last_member_keeps_its_distance(self):
        self.assertEqual(self.places.place(0x1C), 36)

    def test_a_word_after_a_pointer_follows_the_wider_pointer(self):
        self.assertEqual(jt_parts.OffsetMap({0x0: (0, True)}, 16).place(0x4), 8)

    def test_an_offset_inside_a_pointer_is_refused(self):
        with self.assertRaises(ValueError):
            self.places.place(0xA)

    def test_an_offset_that_would_reach_the_next_member_is_refused(self):
        with self.assertRaises(ValueError):
            self.places.place(0xC)

    def test_the_vtable_is_first_on_a_host(self):
        self.assertEqual(jt_parts.OffsetMap({0x0: (8, False)}, 16, 0xC).place(0xC), 0)

    def test_raw_offsets_follow_the_map(self):
        text, moved = jt_parts.rewrite_raw_offsets("F(part, float, 0x14) = 1.0f;", r"\bF\(part, (?P<type>[^,()]+), " + jt_parts.OFFSET, self.places)
        self.assertEqual((text, moved), ("F(part, float, 28) = 1.0f;", 1))

    def test_a_raw_int_that_reads_a_pointer_is_widened(self):
        text, _ = jt_parts.rewrite_raw_offsets("F(part, int, 0x8)", r"\bF\(part, (?P<type>[^,()]+), " + jt_parts.OFFSET, self.places)
        self.assertEqual(text, "F(part, __INTPTR_TYPE__, 16)")

    def test_a_pointer_the_part_does_not_name_is_refused(self):
        with self.assertRaises(ValueError):
            jt_parts.slot_type(jt_parts.Field(0x4, "void *", "owner", ""), self.places, 0x4)


@unittest.skipUnless(shutil.which("clang"), "needs clang")
class PlayerLayout(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        staged = Path(directory.name)
        (staged / "include").mkdir()
        (staged / "src").mkdir()
        (staged / "include" / "sly2.h").write_text("typedef unsigned char u8;\ntypedef int s32;\ntypedef float f32;\n")
        (staged / "include" / "part.h").write_text(PART)
        (staged / "include" / "outer.h").write_text(OUTER)
        part = jt_parts.Part("partOne", "part.h", "PART", 0x4, 0x1C, {"PvPart": 0}, (), 0)
        places = jt_parts.part_map(jt_parts.Layouts(staged, "clang"), part)
        self.text = jt_parts.rewrite_player(PLAYER, [(part, places)])
        (staged / "include" / "jt.h").write_text(self.text)
        (staged / "src" / "view.cpp").write_text(jt_parts.rewrite_view(VIEW, "VIEW", places, places.size))
        self.layouts = layouts = jt_parts.Layouts(staged, "clang")
        self.part, self.player, self.view = layouts.layout("part.h", "PART"), layouts.layout("jt.h", "JT"), layouts.layout("view.cpp", "VIEW")

    def test_the_players_name_is_the_parts_word(self):
        self.assertEqual(self.player.members["speedPart"] - self.player.members["partOne"], self.part.members["speed"])

    def test_the_part_does_not_reach_the_next_field(self):
        self.assertGreaterEqual(self.player.members["after"], self.player.members["partOne"] + self.part.size)

    def test_an_address_kept_in_a_word_is_read_whole(self):
        self.assertRegex(self.text, r"/\* 0x4 \*/ __INTPTR_TYPE__ owner;")

    def test_a_pointer_the_player_does_not_name_keeps_its_retail_offset(self):
        self.assertRegex(self.text, r"/\* 0x10 \*/ void \* ?host_partOne_0xC;")

    def test_the_accessor_returns_the_storage(self):
        self.assertTrue(re.search(r"PvPart\(\) \{ return partOne; \}", self.text))

    def test_a_view_of_the_part_follows_it(self):
        self.assertEqual((self.view.members["second"], self.view.members["speed"]), (self.part.members["apaseg"] + 8, self.part.members["speed"]))

    def test_an_array_inside_a_nested_struct_follows_its_own_stride(self):
        entries = jt_parts.Nested("aentry", "outer.h", "ENTRY", 0xC, 2)
        part = jt_parts.Part("partOne", "outer.h", "OUTER", 0x0, 0x20, {}, (jt_parts.Nested("inner", "outer.h", "INNER", 0, 1, (entries,)),), 0)
        places = jt_parts.part_map(self.layouts, part)
        entry = self.layouts.layout("outer.h", "ENTRY")
        first = self.layouts.layout("outer.h", "OUTER").members["inner"] + self.layouts.layout("outer.h", "INNER").members["aentry"]
        self.assertEqual(places.place(0x18), first + entry.size + entry.members["paseg"])


if __name__ == "__main__":
    unittest.main()

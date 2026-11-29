# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the host versions of Sly 2's EE helpers (port/sly2/host). They build and run a small C program."""

import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

TYPES_HEADER = """\
#ifndef SLY2_TYPES_H
#define SLY2_TYPES_H
typedef signed char s8;
typedef unsigned char u8;
typedef short s16;
typedef unsigned short u16;
typedef int s32;
typedef unsigned int u32;
typedef long s64;
typedef unsigned long u64;
typedef int s128 __attribute__((mode(TI)));
typedef unsigned int u128 __attribute__((mode(TI)));
typedef int QW __attribute__((mode(TI)));
typedef float f32;
typedef double f64;
#endif
"""

PROGRAM = r"""
#include <stdio.h>
#include "vu0inline.h"

static QW Q(float x, float y, float z, float w) {
    u32 words[4] = {Sly2HostBitsOf(x), Sly2HostBitsOf(y), Sly2HostBitsOf(z), Sly2HostBitsOf(w)};
    return Sly2HostPack(words);
}
static QW W(u32 a, u32 b, u32 c, u32 d) {
    u32 words[4] = {a, b, c, d};
    return Sly2HostPack(words);
}
static void Show(const char *name, QW quad) {
    u32 words[4];
    Sly2HostUnpack(quad, words);
    printf("%s %08x %08x %08x %08x\n", name, words[0], words[1], words[2], words[3]);
}

int main(void) {
    u32 high, low;
    Show("rotate", RotateWords3(W(1, 2, 3, 4)));
    Show("interleave", InterleaveLowWords(Sly2HostFloatOf(0xAu), Sly2HostFloatOf(0xBu)));
    Show("join", JoinLowDoublewords(Sly2HostFloatOf(0x80000005u), W(1, 2, 3, 4)));
    Show("floats3", VectorFromFloats3(1.0f, 2.0f, -3.0f));
    Show("quadand", QuadAnd(W(0xFF00FF00u, 1, 2, 3), W(0x0FF00FF0u, 3, 3, 3)));
    Show("quadfromfloat", QuadFromFloat(-1.0f));
    printf("lanex %08x\n", Sly2HostBitsOf(LaneX(W(7, 8, 9, 10))));
    u32 loaded = 0x80000005u;
    Show("holder_float", VectorHolderFromFloat(-1.0f).m_q);
    Show("holder_word", VectorHolderFromWord(0x80000005u).m_q);
    Show("holder_load", VectorHolderLoadWord(&loaded).m_q);
    printf("lanexmoved %08x\n", Sly2HostBitsOf(LaneXMoved(W(7, 8, 9, 10))));
    printf("lanez %08x\n", Sly2HostBitsOf(LaneZ(W(7, 8, 9, 10))));
    printf("laneyg %08x\n", Sly2HostBitsOf(LaneYInGeneralRegister(W(7, 8, 9, 10))));
    printf("lanewordz %08x\n", LaneWordZ(W(7, 8, 9, 10)));
    MultiplyUnsignedWide(0xFFFFFFFFu, 0xFFFFFFFFu, &high, &low);
    printf("multu %08x %08x\n", high, low);
    Show("add", VectorAdd(Q(1.0f, 2.0f, 3.0f, 4.0f), Q(10.0f, 20.0f, 30.0f, 40.0f)));
    Show("truncating_add", VectorAdd(Q(1.0f, 0, 0, 0), W(0x34400000u, 0, 0, 0)));
    Show("sub", VectorSub(Q(5.0f, 5.0f, 5.0f, 5.0f), Q(1.0f, 2.0f, 3.0f, 4.0f)));
    Show("squared", SquaredLength(Q(1.0f, 2.0f, 3.0f, 9.0f)));
    Show("squared_xy", SquaredLengthXy(Q(3.0f, 4.0f, 9.0f, 9.0f)));
    Show("dot", DotProduct(Q(1.0f, 2.0f, 3.0f, 0.0f), Q(4.0f, 5.0f, 6.0f, 0.0f)));
    Show("cross_xy", CrossProduct(Q(1.0f, 0.0f, 0.0f, 0.0f), Q(0.0f, 1.0f, 0.0f, 0.0f)));
    Show("cross", CrossProduct(Q(1.0f, 2.0f, 3.0f, 0.0f), Q(4.0f, 5.0f, 6.0f, 0.0f)));
    Show("sqrt", SqrtX(Q(16.0f, 0, 0, 0)));
    Show("sqrt_negative", SqrtX(Q(-16.0f, 0, 0, 0)));
    Show("reciprocal", ScaleByReciprocalX(Q(2.0f, 4.0f, 6.0f, 8.0f), Q(2.0f, 0, 0, 0)));
    Show("reciprocal_zero", ScaleByReciprocalX(Q(2.0f, -2.0f, 0.0f, 1.0f), Q(0.0f, 0, 0, 0)));
    Show("scalex", VectorScaleX(Q(1.0f, 2.0f, 3.0f, 4.0f), Q(3.0f, 99.0f, 99.0f, 99.0f)));
    Show("multiply_xy", VectorMultiplyXy(Q(2.0f, 3.0f, 4.0f, 5.0f), Q(5.0f, 6.0f, 7.0f, 8.0f)));
    Show("sumxy", SumXyInX(Q(1.5f, 2.5f, 9.0f, 9.0f)));
    Show("point", TransformPoint(Q(1.0f, 2.0f, 3.0f, 1.0f), Q(1, 0, 0, 0), Q(0, 1, 0, 0), Q(0, 0, 1, 0), Q(10, 20, 30, 1)));
    Show("vector_swap", TransformVector(Q(1.0f, 2.0f, 3.0f, 0), Q(0, 1, 0, 0), Q(1, 0, 0, 0), Q(0, 0, 1, 0)));
    printf("sqrt %08x\n", Sly2HostBitsOf(Sqrt(16.0f)));
    printf("sqrt_negative_fpu %08x\n", Sly2HostBitsOf(Sqrt(-16.0f)));
    Show("dotxy", DotProductXy(Q(1.0f, 2.0f, 9.0f, 9.0f), Q(3.0f, 4.0f, 9.0f, 9.0f)));
    Show("rowdots", RowDots(Q(1, 2, 3, 0), Q(4, 5, 6, 0), Q(7, 8, 9, 0), Q(1, 1, 1, 1)));
    Show("zero", VectorZero());
    Show("scaleaddx", ScaleAddX(Q(1, 1, 1, 1), Q(2, 2, 2, 2), Q(3, 0, 0, 0)));
    Show("scaleaddtwo", ScaleAddTwoX(Q(1, 1, 1, 1), Q(2, 2, 2, 2), Q(3, 0, 0, 0), Q(1, 2, 3, 4), Q(10, 0, 0, 0)));
    Show("blend", BlendX(Q(2, 0, 0, 0), Q(1, 2, 3, 4), Q(3, 0, 0, 0), Q(10, 10, 10, 10)));
    Show("max", VectorMaxXyz(Q(1, 5, -2, 0), Q(3, 4, -1, 0)));
    Show("mini", VectorMiniXyz(Q(1, 5, -2, 0), Q(3, 4, -1, 0)));
    Show("fromfloat", VectorFromFloat(1.0f));
    Show("fromword", VectorFromWord(0x80000001u));
    printf("wordx %08x\n", VectorWordX(Q(2.0f, 0, 0, 0)));
    MemoryBarrier();
    EnableInterrupts();
    return 0;
}
"""


def bits(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def floats(*values):
    return tuple(bits(float(value)) for value in values)


@unittest.skipUnless(shutil.which("clang") and shutil.which("clang++"), "needs clang and clang++")
class HostHelpersTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "types.h").write_text(TYPES_HEADER)
        (build / "program.c").write_text(PROGRAM)
        include = ["-I", str(build), "-I", str(HOST / "include")]
        steps = [
            ["clang++", "-std=c++20", "-I", str(ROOT / "port"), "-c", str(ROOT / "port" / "common" / "ps2_float.cpp"),
             "-o", str(build / "ps2_float.o")],
            ["clang++", "-std=c++20", "-I", str(ROOT / "port"), "-I", str(build), "-I", str(HOST / "include"), "-c",
             str(HOST / "ps2_float_c.cpp"), "-o", str(build / "ps2_float_c.o")],
            ["clang", "-std=gnu89", "-Wno-everything"] + include + ["-c", str(build / "program.c"), "-o", str(build / "program.o")],
            ["clang++", str(build / "program.o"), str(build / "ps2_float_c.o"), str(build / "ps2_float.o"), "-o", str(build / "program")],
        ]
        for command in steps:
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError("%s\n%s" % (" ".join(command), result.stderr))
        output = subprocess.run([str(build / "program")], capture_output=True, text=True, check=True).stdout
        cls.results = {line.split()[0]: tuple(int(word, 16) for word in line.split()[1:]) for line in output.splitlines()}

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_rotate_words_puts_word_one_in_word_zero(self):
        self.assertEqual(self.results["rotate"], (2, 3, 1, 4))

    def test_interleave_low_words_puts_low_first_then_high_then_their_sign_extensions(self):
        self.assertEqual(self.results["interleave"], (0xB, 0xA, 0, 0))

    def test_join_low_doublewords_puts_the_sign_extended_high_float_above_low(self):
        self.assertEqual(self.results["join"], (1, 2, 0x80000005, 0xFFFFFFFF))

    def test_vector_from_floats_keeps_x_y_z_and_extends_z_into_w(self):
        self.assertEqual(self.results["floats3"], floats(1.0, 2.0, -3.0) + (0xFFFFFFFF,))

    def test_quad_and_is_a_lane_wise_and(self):
        self.assertEqual(self.results["quadand"], (0x0F000F00, 1, 2, 3))

    def test_quad_from_float_sign_extends_into_word_one(self):
        self.assertEqual(self.results["quadfromfloat"], (bits(-1.0), 0xFFFFFFFF, 0, 0))

    def test_the_holder_forms_hold_what_the_plain_forms_make(self):
        self.assertEqual(self.results["holder_float"], (bits(-1.0), 0xFFFFFFFF, 0, 0))
        self.assertEqual(self.results["holder_word"], (0x80000005, 0xFFFFFFFF, 0, 0))
        self.assertEqual(self.results["holder_load"], self.results["holder_word"])

    def test_lane_x_moved_is_lane_x(self):
        self.assertEqual(self.results["lanexmoved"][0], self.results["lanex"][0])

    def test_lanes_come_out_as_the_words_of_the_quadword(self):
        self.assertEqual((self.results["lanex"][0], self.results["lanez"][0], self.results["laneyg"][0],
                          self.results["lanewordz"][0]), (7, 9, 8, 9))

    def test_unsigned_wide_multiply_gives_high_and_low_words(self):
        self.assertEqual(self.results["multu"], (0xFFFFFFFE, 1))

    def test_add_and_sub_work_lane_by_lane(self):
        self.assertEqual(self.results["add"], floats(11, 22, 33, 44))
        self.assertEqual(self.results["sub"], floats(4, 3, 2, 1))

    def test_addition_truncates_as_the_ps2_does_where_ieee_rounds_up(self):
        # 1.0 + 1.5 ulp: IEEE round-to-nearest-even gives 1 + 2 ulp (0x3F800002), the PS2 truncates to 1 + 1 ulp
        self.assertEqual(self.results["truncating_add"][0], 0x3F800001)

    def test_squared_length_is_in_lane_x_with_y_and_z_squares_above(self):
        self.assertEqual(self.results["squared"], floats(14, 4, 9, 0))

    def test_squared_length_xy(self):
        self.assertEqual(self.results["squared_xy"][0], bits(25.0))

    def test_dot_product(self):
        self.assertEqual(self.results["dot"][0], bits(32.0))

    def test_cross_product_of_the_x_and_y_axes_is_the_z_axis(self):
        self.assertEqual(self.results["cross_xy"][:3], floats(0, 0, 1))

    def test_cross_product_of_two_vectors(self):
        self.assertEqual(self.results["cross"][:3], floats(-3, 6, -3))

    def test_square_root_takes_the_magnitude(self):
        self.assertEqual(self.results["sqrt"][0], bits(4.0))
        self.assertEqual(self.results["sqrt_negative"][0], bits(4.0))

    def test_scaling_by_a_reciprocal(self):
        self.assertEqual(self.results["reciprocal"], floats(1, 2, 3, 4))

    def test_a_zero_divisor_gives_the_largest_magnitude_with_the_operand_sign(self):
        self.assertEqual(self.results["reciprocal_zero"][0], 0x7FFFFFFF)
        self.assertEqual(self.results["reciprocal_zero"][1], 0xFFFFFFFF)

    def test_scale_by_lane_x(self):
        self.assertEqual(self.results["scalex"], floats(3, 6, 9, 12))

    def test_multiply_and_sum_in_the_xy_plane(self):
        self.assertEqual(self.results["multiply_xy"][:2], floats(10, 18))
        self.assertEqual(self.results["sumxy"][0], bits(4.0))

    def test_transform_point_adds_the_translation_row(self):
        self.assertEqual(self.results["point"][:3], floats(11, 22, 33))

    def test_transform_vector_applies_the_rows_without_translation(self):
        self.assertEqual(self.results["vector_swap"][:3], floats(2, 1, 3))

    def test_float_square_root_takes_the_magnitude(self):
        self.assertEqual((self.results["sqrt"][0], self.results["sqrt_negative_fpu"][0]), (bits(4.0), bits(4.0)))

    def test_dot_product_in_the_xy_plane(self):
        self.assertEqual(self.results["dotxy"][:2], floats(11, 8))

    def test_row_dots_dot_each_row_with_the_vector(self):
        self.assertEqual(self.results["rowdots"][:3], floats(6, 15, 24))

    def test_zero_vector(self):
        self.assertEqual(self.results["zero"], (0, 0, 0, 0))

    def test_scale_add_gains_one_in_lane_w_from_vf0(self):
        self.assertEqual(self.results["scaleaddx"], floats(7, 7, 7, 8))
        self.assertEqual(self.results["scaleaddtwo"], floats(17, 27, 37, 48))

    def test_blend(self):
        self.assertEqual(self.results["blend"], floats(32, 34, 36, 38))

    def test_max_and_min_per_lane(self):
        self.assertEqual(self.results["max"][:3], floats(3, 5, -1))
        self.assertEqual(self.results["mini"][:3], floats(1, 4, -2))

    def test_float_and_word_moves_into_lane_x(self):
        self.assertEqual(self.results["fromfloat"][0], bits(1.0))
        self.assertEqual(self.results["fromword"], (0x80000001, 0xFFFFFFFF, 0, 0))
        self.assertEqual(self.results["wordx"][0], bits(2.0))


if __name__ == "__main__":
    unittest.main()

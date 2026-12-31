# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the software Graphics Synthesizer (port/sly2/host/software_gs.cpp), with register writes and packets made here."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

PROGRAM = r"""
#include <cstdio>
#include <cstring>
#include <vector>
#include "software_gs.h"
using namespace sly2::host;

enum : uint8_t { PRIM = 0, RGBAQ = 1, UV = 3, XYZ2 = 5, TEX0 = 6, TEX1 = 0x14, XYOFFSET = 0x18, PRMODECONT = 0x1A, SCISSOR = 0x40, ALPHA = 0x42, COLCLAMP = 0x46,
                 TEST = 0x47, PABE = 0x49, FBA = 0x4A, FRAME = 0x4C, ZBUF = 0x4E, BITBLTBUF = 0x50, TRXPOS = 0x51, TRXREG = 0x52, TRXDIR = 0x53, HWREG = 0x54 };
constexpr uint64_t kAlways = 1ull << 16 | 1ull << 17;  // the depth test is on and passes
constexpr uint32_t kTexture = 0x1000;                  // a block far from the frame and from the depth buffer
static SoftwareGs gs;

static void Frame(uint32_t psm = 0, uint32_t mask = 0) { gs.write_register(FRAME, 1ull << 16 | uint64_t(psm) << 24 | uint64_t(mask) << 32); }
static void Vertex(int x, int y, uint32_t z = 0) { gs.write_register(XYZ2, uint64_t(x * 16) | uint64_t(y * 16) << 16 | uint64_t(z) << 32); }
static void Sprite(uint32_t colour, int x0, int y0, int x1, int y1, uint32_t flags = 0, uint32_t z = 0) {
    gs.write_register(PRIM, 6 | flags);
    gs.write_register(RGBAQ, colour);
    Vertex(x0, y0, z);
    Vertex(x1, y1, z);
}
static void TexturedSprite(int size, uint32_t flags = 0) {
    gs.write_register(PRIM, 6 | 1 << 4 | 1 << 8 | flags);
    gs.write_register(RGBAQ, 0x80808080);
    gs.write_register(UV, 0);
    Vertex(0, 0);
    gs.write_register(UV, uint64_t(size * 16) | uint64_t(size * 16) << 16);
    Vertex(size, size);
}
static void Upload(uint32_t block, uint32_t psm, int width, int height, const std::vector<uint32_t> &words) {
    gs.write_register(BITBLTBUF, uint64_t(block) << 32 | 1ull << 48 | uint64_t(psm) << 56);
    gs.write_register(TRXPOS, 0);
    gs.write_register(TRXREG, uint64_t(width) | uint64_t(height) << 32);
    gs.write_register(TRXDIR, 0);
    std::vector<uint64_t> packet = {uint64_t(words.size() / 4) | 1ull << 15 | 2ull << 58, 0};
    packet.resize(2 + words.size() / 2);
    memcpy(&packet[2], words.data(), words.size() * 4);
    gs.gif(packet.data(), packet.size() * 8);
}
static void Show(int x, int y) { printf("%08x\n", gs.peek(0, 1, 0, x, y)); }

int main(int, char **argv) {
    const char *scenario = argv[1];
    gs.write_register(PRMODECONT, 1);
    gs.write_register(SCISSOR, 63ull << 16 | 63ull << 48);
    gs.write_register(TEST, kAlways);
    gs.write_register(ZBUF, 0x40);
    gs.write_register(COLCLAMP, 1);
    Frame();
    if (!strcmp(scenario, "sprite")) {  // the right and the bottom edge are not drawn
        Sprite(0x11223344, 2, 2, 4, 4);
        Show(1, 2), Show(2, 2), Show(3, 3), Show(4, 3);
    } else if (!strcmp(scenario, "triangle")) {  // one colour a corner, mixed between them
        gs.write_register(PRIM, 3 | 1 << 3);
        gs.write_register(RGBAQ, 0), Vertex(0, 0);
        gs.write_register(RGBAQ, 0x80), Vertex(32, 0);
        gs.write_register(RGBAQ, 0), Vertex(0, 32);
        Show(8, 0), Show(16, 0), Show(31, 31);
    } else if (!strcmp(scenario, "scissor")) {
        gs.write_register(SCISSOR, 4ull | 5ull << 16 | 63ull << 48);
        Sprite(0xFF, 0, 0, 16, 16);
        Show(3, 0), Show(4, 0), Show(5, 0), Show(6, 0);
    } else if (!strcmp(scenario, "depth")) {  // greater or equal: the nearer sprite stays
        gs.write_register(TEST, 1ull << 16 | 2ull << 17);
        Sprite(0x11, 0, 0, 8, 8, 0, 100);
        Sprite(0x22, 0, 0, 8, 8, 0, 50);
        Show(0, 0);
    } else if (!strcmp(scenario, "blend")) {  // source over destination by the source's alpha, 0x80 is one
        Sprite(0x00000040, 0, 0, 8, 8);
        gs.write_register(ALPHA, 0x44);
        Sprite(0x40800000, 0, 0, 8, 8, 1 << 6);
        Show(0, 0);
    } else if (!strcmp(scenario, "wrap")) {  // without the clamp a sum keeps its low eight bits: how the game counts its shadows
        gs.write_register(COLCLAMP, 0);
        gs.write_register(ALPHA, 0x48);
        Sprite(0x0000FF00, 0, 0, 8, 8);
        Sprite(0x80000200, 0, 0, 8, 8, 1 << 6);
        Show(0, 0);
    } else if (!strcmp(scenario, "mask")) {  // one bit of the frame buffer
        Sprite(0xFFFFFFFF, 0, 0, 8, 8);
        Frame(0, ~0x100u);
        Sprite(0, 0, 0, 8, 8);
        Show(0, 0);
    } else if (!strcmp(scenario, "destination alpha")) {  // only where the alpha's high bit is clear
        Sprite(0x80000011, 0, 0, 1, 1);
        Sprite(0x00000011, 1, 0, 2, 1);
        gs.write_register(TEST, kAlways | 1 << 14);
        Sprite(0x22, 0, 0, 2, 1);
        Show(0, 0), Show(1, 0);
    } else if (!strcmp(scenario, "alpha bit")) {
        gs.write_register(FBA, 1);
        Sprite(0x01000011, 0, 0, 1, 1);
        Show(0, 0);
    } else if (!strcmp(scenario, "upload")) {  // the pixels of a page are not in the order of their lines
        std::vector<uint32_t> pixels(64);
        for (uint32_t index = 0; index < 64; index++) pixels[index] = 0x80000000 | index;
        Upload(kTexture, 0, 8, 8, pixels);
        gs.write_register(TEX0, uint64_t(kTexture) | 1ull << 14 | 3ull << 26 | 3ull << 30 | 1ull << 34 | 1ull << 35);
        TexturedSprite(8);
        Show(0, 0), Show(7, 0), Show(0, 7), Show(7, 7);
    } else if (!strcmp(scenario, "palette")) {
        std::vector<uint32_t> colours(256), indices(64 / 4);
        for (uint32_t index = 0; index < 256; index++) colours[index] = 0x80000000 | index * 0x101;
        for (uint32_t index = 0; index < 16; index++) indices[index] = 0x04030201 + index * 0x04040404;
        Upload(kTexture + 0x40, 0, 16, 16, colours);
        Upload(kTexture, 0x13, 8, 8, indices);
        gs.write_register(TEX0, uint64_t(kTexture) | 1ull << 14 | 0x13ull << 20 | 3ull << 26 | 3ull << 30 | 1ull << 34 | 1ull << 35
                                | uint64_t(kTexture + 0x40) << 37 | 1ull << 61);
        TexturedSprite(8);
        Show(0, 0), Show(1, 0), Show(0, 1);
    } else if (!strcmp(scenario, "short palette")) {  // the size says eight colours, the data ends after four
        Upload(kTexture + 0x40, 0, 8, 1, {0x80332211, 0, 0, 0});
        Upload(kTexture, 0x14, 8, 8, std::vector<uint32_t>(8));
        gs.write_register(TEX0, uint64_t(kTexture) | 1ull << 14 | 0x14ull << 20 | 3ull << 26 | 3ull << 30 | 1ull << 34 | 1ull << 35
                                | uint64_t(kTexture + 0x40) << 37 | 1ull << 61);
        TexturedSprite(8);
        Show(0, 0);
    } else if (!strcmp(scenario, "same memory")) {  // the 32-bit frame as 16-bit pixels: the halves of a word lie eight apart
        Sprite(0x80C04020, 0, 0, 8, 8);
        printf("%04x %04x\n", gs.peek(0, 1, 2, 0, 0), gs.peek(0, 1, 2, 8, 0));
    } else if (!strcmp(scenario, "texture in depth")) {  // it is drawn before the primitive after it writes the depth
        Upload(0x800, 0, 8, 8, std::vector<uint32_t>(64, 0x80332211));
        gs.write_register(TEX0, uint64_t(0x800) | 1ull << 14 | 3ull << 26 | 3ull << 30 | 1ull << 34 | 1ull << 35);
        gs.write_register(TEST, kAlways | 1 | 1 << 12);  // no pixel passes, and then the frame only is written
        gs.write_register(PRIM, 6 | 1 << 4 | 1 << 8);
        gs.write_register(UV, 0), Vertex(0, 40);
        gs.write_register(UV, 128 | 128 << 16), Vertex(8, 48);
        gs.write_register(TEST, kAlways);
        Sprite(0x80000000, 0, 0, 64, 32, 0, 0x01010101);
        Show(0, 40), Show(7, 47);
    } else if (!strcmp(scenario, "frame as texture")) {  // the second sprite reads what the first has drawn, or what was there before
        for (int step = 1; step <= 2; step++) {
            Sprite(0x80000001, 0, 0, 8, 64), Sprite(0x80000002, 8, 0, 64, 64);
            gs.write_register(TEX0, 1ull << 14 | 6ull << 26 | 6ull << 30 | 1ull << 34 | 1ull << 35);
            gs.write_register(PRIM, 6 | 1 << 4 | 1 << 8);
            for (int index = 0; index < 2; index++) {
                const int from = 8 * index * step, to = from + 8 * step;
                gs.write_register(UV, from * 16), Vertex(to, 0);
                gs.write_register(UV, (from + 8) * 16 | 64 * 16 << 16), Vertex(to + 8, 64);
            }
            Show(8 * step, 50), Show(16 * step, 50);
        }
    } else if (!strcmp(scenario, "split packet")) {  // a tag's data goes on in the next call
        const uint64_t packet[] = {2ull | 1ull << 15 | 1ull << 60, 0xE, 6, PRIM, 0x77, RGBAQ};
        gs.gif(packet, 32);
        gs.gif(&packet[4], 16);
        Vertex(0, 0), Vertex(1, 1);
        Show(0, 0);
    } else if (!strcmp(scenario, "first colour")) {  // the colour comes before the tag's coordinates, whose Q is 0
        std::vector<uint32_t> pixels(64);
        for (uint32_t index = 0; index < 64; index++) pixels[index] = 0x80000000 | index;
        Upload(kTexture, 0, 8, 8, pixels);
        gs.write_register(TEX0, uint64_t(kTexture) | 1ull << 14 | 3ull << 26 | 3ull << 30 | 1ull << 34 | 1ull << 35);
        constexpr uint64_t kOne = 0x3F800000, kSize = 8 * 16;
        const uint64_t packet[] = {1ull | 1ull << 15 | 1ull << 46 | uint64_t(4 | 1 << 4) << 47 | 9ull << 60, 0x525252521, 0x80ull | 0x80ull << 32, 0x80ull | 0x80ull << 32,
                                   0, 0, 0, 0, kOne, 0, kSize, 0, kOne << 32, 0, kSize << 32, 0, kOne | kOne << 32, 0, kSize | kSize << 32, 0};
        gs.gif(packet, sizeof(packet)), gs.gif(packet, sizeof(packet));  // the second one follows a tag that left a Q of 0
        Show(0, 0), Show(6, 0), Show(1, 6);
    } else if (!strcmp(scenario, "check")) {
        // an 8x8 texture of 32-bit colours, or one of 16 colours with its palette, and what may be wrong with them
        const char *fault = argv[2];
        const auto is = [&](const char *name) { return !strcmp(fault, name); };
        const bool indexed = is("indexed") || is("late palette") || is("unused colour") || is("short palette");
        const std::vector<uint32_t> texels(64, is("short palette") ? 0xFFFFFFFF : 0x11111111);
        Frame();
        if (!is("no transfer")) Upload(kTexture, indexed ? 0x14 : 0, 8, 8, std::vector<uint32_t>(texels.begin(), texels.begin() + (indexed ? 8 : is("short") ? 32 : 64)));
        if (is("overwritten")) Upload(kTexture - 32, 0, 64, 40, std::vector<uint32_t>(64 * 40, 7));
        if (indexed && !is("late palette")) Upload(kTexture + 32, 0, 8, 2, std::vector<uint32_t>(is("indexed") ? 16 : 12, 0x80402010));
        const uint64_t palette = indexed ? 0x14ull << 20 | uint64_t(kTexture + 32) << 37 | 1ull << 61 : 0;
        gs.write_register(TEX0, uint64_t(kTexture) | 1ull << 14 | 3ull << 26 | 3ull << 30 | 1ull << 34 | 1ull << 35 | palette);
        if (is("late palette")) Upload(kTexture + 32, 0, 8, 2, std::vector<uint32_t>(16, 0x80402010));
        TexturedSprite(8);
        gs.draw_queued();
    }
}
"""


@unittest.skipUnless(shutil.which("clang++"), "needs clang++")
class SoftwareGsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        source = Path(cls.directory.name) / "program.cpp"
        source.write_text(PROGRAM)
        cls.program = Path(cls.directory.name) / "program"
        done = subprocess.run(["clang++", "-std=c++20", "-O1", "-w", "-I", str(HOST), "-I", str(ROOT / "port"), "-I", str(ROOT / "port" / "common"), str(source),
                               str(HOST / "software_gs.cpp"), str(HOST / "texture_check.cpp"), str(ROOT / "port" / "common" / "parallel.cpp"), "-o", str(cls.program)],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def faults(self, scenario):
        finished = subprocess.run([str(self.program), "check", scenario], capture_output=True, text=True, timeout=60, env={"SLY2_TRACE_TEXTURES": "1"})
        self.assertEqual(finished.returncode, 0, finished.stderr)
        return [line.split("; ")[0] for line in finished.stderr.splitlines() if line.startswith("texture: ")]

    def test_the_check_says_nothing_of_a_texture_in_its_place(self):
        self.assertEqual(self.faults("right"), [])

    def test_the_check_says_nothing_of_a_palette_in_its_place(self):
        self.assertEqual(self.faults("indexed"), [])

    def test_the_check_says_nothing_of_a_missing_colour_no_texel_has(self):
        self.assertEqual(self.faults("unused colour"), [])

    def test_the_check_tells_a_missing_colour_that_a_texel_has(self):
        self.assertEqual(self.faults("short palette"), ["texture: 8x8 at block 0x1000, format 0x14: its palette at block 0x1020 was written by nothing"])

    def test_the_check_tells_a_palette_loaded_before_its_transfer(self):
        self.assertEqual(self.faults("late palette"), ["texture: 8x8 at block 0x1000, format 0x14: its palette at block 0x1020 was written by nothing"])

    def test_the_check_tells_a_texture_that_was_never_transferred(self):
        self.assertEqual(self.faults("no transfer"), ["texture: 8x8 at block 0x1000, format 0, level 0: written by nothing"])

    def test_the_check_tells_a_texture_that_was_overwritten(self):
        self.assertEqual(self.faults("overwritten"), ["texture: 8x8 at block 0x1000, format 0, level 0: written by a transfer to block 0xfe0, format 0, 64x40"])

    def test_the_check_tells_a_transfer_cut_short(self):
        self.assertEqual(self.faults("short"), ["texture: 8x8 at block 0x1000, format 0, level 0: written by nothing"])

    def output(self, scenario):
        finished = subprocess.run([str(self.program), scenario], capture_output=True, text=True, timeout=60)
        self.assertEqual(finished.returncode, 0, finished.stderr)
        return finished.stdout.splitlines()

    def test_a_sprite_leaves_out_its_right_and_bottom_edge(self):
        self.assertEqual(self.output("sprite"), ["00000000", "11223344", "11223344", "00000000"])

    def test_a_smooth_triangle_mixes_its_corners(self):
        self.assertEqual(self.output("triangle"), ["00000020", "00000040", "00000000"])

    def test_the_scissor_includes_both_its_ends(self):
        self.assertEqual(self.output("scissor"), ["00000000", "000000ff", "000000ff", "00000000"])

    def test_the_depth_test_keeps_the_nearer_pixel(self):
        self.assertEqual(self.output("depth"), ["00000011"])

    def test_blending_by_the_source_alpha(self):
        self.assertEqual(self.output("blend"), ["40400020"])

    def test_a_sum_wraps_when_the_clamp_is_off(self):
        self.assertEqual(self.output("wrap"), ["80000100"])

    def test_the_frame_mask_keeps_single_bits(self):
        self.assertEqual(self.output("mask"), ["fffffeff"])

    def test_the_destination_alpha_test(self):
        self.assertEqual(self.output("destination alpha"), ["80000011", "00000022"])

    def test_the_alpha_bit_can_be_forced(self):
        self.assertEqual(self.output("alpha bit"), ["81000011"])

    def test_an_uploaded_texture_is_drawn(self):
        self.assertEqual(self.output("upload"), ["80000000", "80000007", "80000038", "8000003f"])

    def test_a_texture_looks_its_colours_up(self):
        # the ninth index finds the seventeenth colour: a palette of 256 is stored with its second and third eight exchanged
        self.assertEqual(self.output("palette"), ["80000101", "80000202", "80001111"])

    def test_an_upload_that_ends_early_keeps_the_pixels_that_came(self):
        self.assertEqual(self.output("short palette"), ["80332211"])

    def test_sixteen_bit_pixels_share_the_words_of_the_frame(self):
        self.assertEqual(self.output("same memory"), ["4020 80c0"])

    def test_a_texture_may_lie_in_the_depth_buffer(self):
        self.assertEqual(self.output("texture in depth"), ["80332211", "80332211"])

    def test_a_sprite_reads_what_the_one_before_it_drew(self):
        self.assertEqual(self.output("frame as texture"), ["80000001", "80000001", "80000001", "80000001"])

    def test_a_packet_may_come_in_pieces(self):
        self.assertEqual(self.output("split packet"), ["00000077"])

    def test_a_colour_before_the_first_coordinates_has_a_q_of_one(self):
        self.assertEqual(self.output("first colour"), ["80000000", "80000006", "80000031"])


if __name__ == "__main__":
    unittest.main()

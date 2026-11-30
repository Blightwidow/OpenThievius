# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whole pictures: GS register writes sent down the game's own DMA path, drawn in a hidden window, compared with a reference.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp), clang and SDL3 (pkg-config). Each scene is a list of GS
register writes. The program sends them as one GIF packet in a chain that the game's DMAS builds and func_00241728 starts, lets the
host device walk it, draws the frame in a hidden window and writes every pixel of it to a file. port/tools/frame_compare.py
computes the picture the chip would make from the same scene (written from the public hardware description, not from the
renderer) and the two are compared everywhere but along the primitives' edges.

When a comparison fails the message says how many pixels differ and where. Set SLY2_FRAME_ARTIFACTS=<directory> to also get three
PNGs per failed scene: the frame as drawn, the reference (grey where the comparison skips) and the differences in red.
"""

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "port" / "tools"))

import frame_compare as fc  # noqa: E402
import sly2_window_build as build_tools  # noqa: E402

PROGRAM = build_tools.PROGRAM_PRELUDE + r"""
alignas(16) static uint64_t g_buffer[2048];
alignas(16) static unsigned char g_dmas[0x100];

// argv[1]: a scene (a line per register write: the data and the register address, in hex); argv[2]: where the frame goes
int main(int, char **argv) {
    std::vector<std::pair<uint64_t, uint64_t>> writes;
    if (FILE *scene = fopen(argv[1], "r")) {
        unsigned long long data, reg;
        while (fscanf(scene, "%llx %llx", &data, &reg) == 2) writes.emplace_back(data, reg);
        fclose(scene);
    }
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    sly2_host_dma_register_region(g_buffer, sizeof g_buffer);
    openrac_guest_gs_reset();
    sly2_host_gs_connect();
    sly2_host_mmio_start();

    std::string error;
    sly2::host::DisplayWindowConfig config;
    config.hidden = true;
    config.vsync = false;
    auto window = sly2::host::DisplayWindow::open(config, error);
    if (!window) { printf("no window: %s\n", error.c_str()); return 3; }
    window->connect();

    std::vector<uint64_t> packet;
    Packet(packet, writes);
    new (g_dmas) DMAS;  // the compiler-made constructor (retail's __4DMAS)
    AllocStatic__4DMASiP2QW(g_dmas, 1024, g_buffer);
    AddDmaCnt__4DMAS(g_dmas);
    AddDmaBulk__4DMASiP2QW(g_dmas, int(packet.size() / 2), packet.data());
    AddDmaEnd__4DMAS(g_dmas);
    unsigned count = 0;
    void *first = nullptr;
    Detach__4DMASPiPP2QW(g_dmas, &count, &first);
    volatile uint32_t *gif = static_cast<volatile uint32_t *>(sceDmaGetChan(2));
    func_00241728(const_cast<uint32_t *>(gif), first);
    for (int attempt = 0; attempt < 2000 && (*gif & 0x100); attempt++) std::this_thread::sleep_for(std::chrono::milliseconds(1));
    sly2_host_mmio_stop();

    std::vector<uint8_t> frame;
    int width = 0, height = 0;
    bool read = false;
    window->present([&] { read = window->read_frame(frame, width, height); });
    if (!read) { printf("no frame\n"); return 4; }
    FILE *out = fopen(argv[2], "wb");
    fprintf(out, "%d %d\n", width, height);
    fwrite(frame.data(), 1, frame.size(), out);
    fclose(out);
    printf("draws %zu vertices %zu\n", window->last_draws(), window->last_vertices());
    return 0;
}
"""

# GS registers (public hardware description)
PRIM, RGBAQ, XYZ2, XYOFFSET_1, ALPHA_1, SCISSOR_1, TEST_1, FRAME_1 = 0x00, 0x01, 0x05, 0x18, 0x42, 0x40, 0x47, 0x4C
TRIANGLE, SPRITE = 3, 6
GOURAUD, ALPHA_BLEND = 1 << 3, 1 << 6
WINDOW_OFFSET = (2048 - 320) * 16, (2048 - 224) * 16  # the console's usual: the middle of the 4096 square is the picture's middle
SOURCE_OVER_DESTINATION = 0x44  # ALPHA_1: (Cs - Cd) * As >> 7 + Cd


class Scene:
    """Register writes for the program and the same draws for the reference."""

    def __init__(self, scissor=(0, 0, 639, 447)):
        self.scissor = scissor
        self.writes = [
            (WINDOW_OFFSET[0] | (WINDOW_OFFSET[1] << 32), XYOFFSET_1),
            (10 << 16, FRAME_1),  # 640 pixels wide, 32-bit colour, at the start of the frame buffer
            (scissor[0] | (scissor[2] << 16) | (scissor[1] << 32) | (scissor[3] << 48), SCISSOR_1),
            (0x30000, TEST_1),  # depth test always passes
            (SOURCE_OVER_DESTINATION, ALPHA_1),
        ]
        self.primitives = []

    def point(self, x, y):
        """The vertex register and the picture coordinate it gives, to a sixteenth of a pixel."""
        register_x = WINDOW_OFFSET[0] + round(x * 16)
        register_y = WINDOW_OFFSET[1] + round(y * 16)
        return register_x | (register_y << 16) | (0x800000 << 32), fc.screen(register_x, WINDOW_OFFSET[0]), fc.screen(register_y, WINDOW_OFFSET[1])

    def colour_write(self, colour, alpha):
        return colour[0] | (colour[1] << 8) | (colour[2] << 16) | (alpha << 24) | (0x3F800000 << 32), RGBAQ

    def add(self, kind, corners, gouraud=False, blend_alpha=None, left_out=False):
        """corners: [(x, y, (red, green, blue))]. blend_alpha: the vertices' alpha (0x80 is 1.0) when the draw blends. left_out: the
        renderer leaves the draw out on purpose (see the clear-skipping test), so the reference does not draw it."""
        prim = (TRIANGLE if kind == "triangle" else SPRITE) | (GOURAUD if gouraud else 0) | (ALPHA_BLEND if blend_alpha is not None else 0)
        self.writes.append((prim, PRIM))
        vertices = []
        for x, y, colour in corners:
            register, screen_x, screen_y = self.point(x, y)
            self.writes.append(self.colour_write(colour, blend_alpha if blend_alpha is not None else 0x80))
            self.writes.append((register, XYZ2))
            vertices.append(fc.Vertex(screen_x, screen_y, colour))
        if not left_out:
            self.primitives.append(fc.Primitive(kind, vertices, gouraud, blend_alpha))

    def text(self):
        return "".join("%x %x\n" % write for write in self.writes)

    def reference(self, width, height):
        reference = fc.Reference(width, height, self.scissor)
        for primitive in self.primitives:
            reference.draw(primitive)
        return reference


def flat_triangle():
    scene = Scene()
    scene.add("triangle", [(100, 80, (40, 200, 90)), (300, 80, (40, 200, 90)), (100, 260, (40, 200, 90))])
    return scene


def sprite():
    scene = Scene()
    scene.add("sprite", [(200, 100, (200, 60, 30)), (440, 300, (200, 60, 30))])
    return scene


def gouraud_triangle():
    scene = Scene()
    scene.add("triangle", [(320, 40, (255, 0, 0)), (520, 360, (0, 255, 0)), (120, 360, (0, 0, 255))], gouraud=True)
    return scene


def overlapping_sprites():
    scene = Scene()
    scene.add("sprite", [(60, 60, (250, 250, 0)), (400, 300, (250, 250, 0))])
    scene.add("sprite", [(200, 150, (0, 120, 250)), (560, 400, (0, 120, 250))])
    return scene


def clipped_sprite():
    scene = Scene(scissor=(160, 120, 479, 269))
    scene.add("sprite", [(100, 60, (220, 220, 220)), (540, 400, (220, 220, 220))])
    return scene


def frame_fill():
    """The game clears and fades with an opaque sprite as tall as the frame. The renderer clears the frame itself and leaves such
    fills out (DirectRenderer's full-frame-scissor rule: a scissor 400 lines or more, or 200 to 240 in the low-resolution mode)."""
    scene = Scene(scissor=(0, 0, 639, 447))
    scene.add("sprite", [(0, 0, (90, 90, 90)), (640, 448, (90, 90, 90))], left_out=True)
    return scene


def low_resolution_frame_fill():
    scene = Scene(scissor=(0, 0, 639, 223))
    scene.add("sprite", [(0, 0, (90, 90, 90)), (640, 224, (90, 90, 90))], left_out=True)
    return scene


def blended_sprite():
    scene = Scene()
    scene.add("sprite", [(50, 50, (0, 0, 255)), (350, 300, (0, 0, 255))])
    scene.add("sprite", [(200, 150, (255, 0, 0)), (500, 400, (255, 0, 0))], blend_alpha=0x40)
    return scene


SCENES = {"flat_triangle": flat_triangle, "sprite": sprite, "gouraud_triangle": gouraud_triangle,
          "overlapping_sprites": overlapping_sprites, "clipped_sprite": clipped_sprite, "blended_sprite": blended_sprite,
          "frame_fill": frame_fill, "low_resolution_frame_fill": low_resolution_frame_fill}


@unittest.skipUnless(build_tools.available(), "needs a sly2-decomp checkout, clang and SDL3 (pkg-config)")
class FrameOracleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = build_tools.make_build_directory()
        cls.binary = build_tools.build_program(PROGRAM, cls.build, "game_frames")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def check_scene(self, name):
        scene = SCENES[name]()
        scene_file = self.build / (name + ".scene")
        frame_file = self.build / (name + ".frame")
        scene_file.write_text(scene.text())
        done = subprocess.run([str(self.binary), str(scene_file), str(frame_file)], capture_output=True, text=True, timeout=120)
        if done.returncode == 3:
            self.skipTest(done.stdout.strip())  # no window or GL context can be opened here (a session with no display)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        width, height, frame = fc.read_frame_file(frame_file)
        reference = scene.reference(width, height)
        comparison = fc.compare(reference, frame)
        message = comparison.describe()
        artifacts = os.environ.get("SLY2_FRAME_ARTIFACTS")
        if not comparison.ok and artifacts:
            message += "\n" + "\n".join(fc.write_artifacts(artifacts, name, reference, frame, comparison))
        self.assertGreater(comparison.compared, width * height // 2, "the comparison skipped most of the frame")
        self.assertTrue(comparison.ok, name + ": " + message)

    def test_a_flat_triangle(self):
        self.check_scene("flat_triangle")

    def test_a_sprite(self):
        self.check_scene("sprite")

    def test_a_gouraud_triangle(self):
        self.check_scene("gouraud_triangle")

    def test_a_later_sprite_covers_an_earlier_one(self):
        self.check_scene("overlapping_sprites")

    def test_the_scissor_box_clips_a_sprite(self):
        self.check_scene("clipped_sprite")

    def test_a_blended_sprite_mixes_with_what_is_under_it(self):
        self.check_scene("blended_sprite")

    def test_an_opaque_fill_of_the_whole_frame_is_left_to_the_renderers_own_clear(self):
        self.check_scene("frame_fill")

    def test_the_same_fill_in_the_low_resolution_mode_is_left_out_too(self):
        self.check_scene("low_resolution_frame_fill")


if __name__ == "__main__":
    unittest.main()

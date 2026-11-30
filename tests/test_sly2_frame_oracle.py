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
alignas(16) static uint64_t g_buffer[8192];
alignas(16) static unsigned char g_dmas[0x100];

// argv[1]: a scene, a line per item: "w <data> <register>" a register write, "i <low> <high>" a quadword of image data (hex); argv[2]:
// where the frame goes. Consecutive writes make one A+D packet and consecutive image lines one IMAGE packet, sent in order.
int main(int, char **argv) {
    std::vector<uint64_t> packet;
    if (FILE *scene = fopen(argv[1], "r")) {
        char kind;
        unsigned long long first, second;
        std::vector<std::pair<uint64_t, uint64_t>> writes;
        std::vector<uint64_t> image;
        auto flush = [&] {
            if (!writes.empty()) Packet(packet, writes);
            if (!image.empty()) {  // a GIF tag: NLOOP quadwords, EOP, FLG 2 (image)
                packet.push_back(image.size() / 2 | (1ull << 15) | (2ull << 58));
                packet.push_back(0);
                packet.insert(packet.end(), image.begin(), image.end());
            }
            writes.clear();
            image.clear();
        };
        char previous = 0;
        while (fscanf(scene, " %c %llx %llx", &kind, &first, &second) == 3) {
            if (kind != previous) flush();
            previous = kind;
            if (kind == 'w') writes.emplace_back(first, second);
            else { image.push_back(first); image.push_back(second); }
        }
        flush();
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

    new (g_dmas) DMAS;  // the compiler-made constructor (retail's __4DMAS)
    AllocStatic__4DMASiP2QW(g_dmas, 4096, g_buffer);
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
PRIM, RGBAQ, UV, XYZ2, TEX0_1, TEX1_1, XYOFFSET_1, ALPHA_1, SCISSOR_1, TEST_1, FRAME_1 = 0x00, 0x01, 0x03, 0x05, 0x06, 0x14, 0x18, 0x42, 0x40, 0x47, 0x4C
BITBLTBUF, TRXPOS, TRXREG, TRXDIR, TEXFLUSH = 0x50, 0x51, 0x52, 0x53, 0x3F
TEXTURE_ADDRESS = 8192  # the texture's block (64 words each), past the 640 x 448 frame
PALETTE_ADDRESS = 8448  # a palette's block, after the texture's room
TRIANGLE, SPRITE = 3, 6
GOURAUD, ALPHA_BLEND = 1 << 3, 1 << 6
WINDOW_OFFSET = (2048 - 320) * 16, (2048 - 224) * 16  # the console's usual: the middle of the 4096 square is the picture's middle
SOURCE_OVER_DESTINATION = 0x44  # ALPHA_1: (Cs - Cd) * As >> 7 + Cd


class Scene:
    """Register writes and image data for the program, in order, and the same draws for the reference."""

    def __init__(self, scissor=(0, 0, 639, 447)):
        self.scissor = scissor
        self.items = []  # ("w", (data, register)) or ("i", (low, high)): what the program sends, in order
        self.write(WINDOW_OFFSET[0] | (WINDOW_OFFSET[1] << 32), XYOFFSET_1)
        self.write(10 << 16, FRAME_1)  # 640 pixels wide, 32-bit colour, at the start of the frame buffer
        self.write(scissor[0] | (scissor[2] << 16) | (scissor[1] << 32) | (scissor[3] << 48), SCISSOR_1)
        self.write(0x30000, TEST_1)  # depth test always passes
        self.write(SOURCE_OVER_DESTINATION, ALPHA_1)
        self.primitives = []
        self.textures = {}  # texture block -> rows of (red, green, blue) texels, as uploaded

    def write(self, data, register):
        self.items.append(("w", (data, register)))

    def point(self, x, y):
        """The vertex register and the picture coordinate it gives, to a sixteenth of a pixel."""
        register_x = WINDOW_OFFSET[0] + round(x * 16)
        register_y = WINDOW_OFFSET[1] + round(y * 16)
        return register_x | (register_y << 16) | (0x800000 << 32), fc.screen(register_x, WINDOW_OFFSET[0]), fc.screen(register_y, WINDOW_OFFSET[1])

    def colour_write(self, colour, alpha):
        return colour[0] | (colour[1] << 8) | (colour[2] << 16) | (alpha << 24) | (0x3F800000 << 32)

    def upload_texture(self, rows, block=TEXTURE_ADDRESS):
        """Send a texture (rows of (red, green, blue) texels, 32-bit colour, a width that is a power of two) to the block."""
        height, width = len(rows), len(rows[0])
        self.write(block << 32 | (max(width // 64, 1) << 48), BITBLTBUF)  # destination block, its width in 64 pixel units, format 0
        self.write(0, TRXPOS)
        self.write(width | (height << 32), TRXREG)
        self.write(0, TRXDIR)  # host to local
        texels = [texel for row in rows for texel in row]
        for index in range(0, len(texels), 4):
            words = [texel[0] | (texel[1] << 8) | (texel[2] << 16) | (0x80 << 24) for texel in texels[index:index + 4]]
            words += [0] * (4 - len(words))
            self.items.append(("i", (words[0] | (words[1] << 32), words[2] | (words[3] << 32))))
        self.write(0, TEXFLUSH)
        self.textures[block] = rows

    def upload_palette_texture(self, indices, palette, block=TEXTURE_ADDRESS, palette_block=PALETTE_ADDRESS):
        """Send an 8-bit texture (rows of palette indices, a width that is a multiple of 16) to the block and its palette (index -> (red,
        green, blue), 256 entries, 32-bit colour) to the palette block, in the order the console stores a palette that is read as CSM1:
        entry i sits at i with bits 3 and 4 swapped (public hardware description). Returns the rows of colours a texel shows."""
        height, width = len(indices), len(indices[0])
        self.write(block << 32 | (max(width // 64, 1) << 48) | (0x13 << 56), BITBLTBUF)  # format 0x13: 8-bit indices
        self.write(0, TRXPOS)
        self.write(width | (height << 32), TRXREG)
        self.write(0, TRXDIR)
        data = bytes(index for row in indices for index in row)
        data += bytes(-len(data) % 16)
        for offset in range(0, len(data), 16):
            low, high = int.from_bytes(data[offset:offset + 8], "little"), int.from_bytes(data[offset + 8:offset + 16], "little")
            self.items.append(("i", (low, high)))
        stored = [None] * 256
        for index in range(256):
            stored[(index & 0xE7) | ((index & 0x08) << 1) | ((index & 0x10) >> 1)] = palette[index]
        self.write(palette_block << 32 | (1 << 48), BITBLTBUF)  # the palette is a 16 x 16 image of 32-bit colour
        self.write(0, TRXPOS)
        self.write(16 | (16 << 32), TRXREG)
        self.write(0, TRXDIR)
        for index in range(0, 256, 4):
            words = [stored[entry][0] | (stored[entry][1] << 8) | (stored[entry][2] << 16) | (0x80 << 24) for entry in range(index, index + 4)]
            self.items.append(("i", (words[0] | (words[1] << 32), words[2] | (words[3] << 32))))
        self.write(0, TEXFLUSH)
        rows = [[palette[index] for index in row] for row in indices]
        self.textures[block] = rows
        return rows

    def select_palette_texture(self, rows, block=TEXTURE_ADDRESS, palette_block=PALETTE_ADDRESS):
        """TEX0_1 for an uploaded 8-bit texture: decal, nearest, its palette loaded (CLD 1) from the 32-bit palette block."""
        height, width = len(rows), len(rows[0])
        log_width, log_height = width.bit_length() - 1, height.bit_length() - 1
        self.write(block | (max(width // 64, 1) << 14) | (0x13 << 20) | (log_width << 26) | (log_height << 30) | (1 << 34) | (1 << 35)
                   | (palette_block << 37) | (0 << 51) | (0 << 55) | (0 << 56) | (1 << 61), TEX0_1)
        self.write(0, TEX1_1)
        return rows

    def select_texture(self, rows, block=TEXTURE_ADDRESS, function=1):
        """TEX0_1 for the uploaded texture: decal, with its alpha, nearest filtering; returns the rows."""
        height, width = len(rows), len(rows[0])
        log_width, log_height = width.bit_length() - 1, height.bit_length() - 1
        self.write(block | (max(width // 64, 1) << 14) | (log_width << 26) | (log_height << 30) | (1 << 34) | (function << 35), TEX0_1)
        self.write(0, TEX1_1)  # nearest, no mipmaps
        return rows

    def add(self, kind, corners, gouraud=False, blend_alpha=None, left_out=False, texture=None):
        """corners: [(x, y, (red, green, blue))], or [(x, y, colour, (u, v))] with the uv in texels when `texture` (rows, as given
        to select_texture) is. blend_alpha: the vertices' alpha (0x80 is 1.0) when the draw blends. left_out: the renderer leaves
        the draw out on purpose (see the clear-skipping test), so the reference does not draw it."""
        prim = ((TRIANGLE if kind == "triangle" else SPRITE) | (GOURAUD if gouraud else 0) | (ALPHA_BLEND if blend_alpha is not None else 0)
                | ((1 << 4) | (1 << 8) if texture is not None else 0))  # TME and FST (uv, not st)
        self.write(prim, PRIM)
        vertices = []
        for corner in corners:
            x, y, colour = corner[:3]
            register, screen_x, screen_y = self.point(x, y)
            uv = corner[3] if texture is not None else None
            if uv is not None:
                self.write(round(uv[0] * 16) | (round(uv[1] * 16) << 16), UV)
            self.write(self.colour_write(colour, blend_alpha if blend_alpha is not None else 0x80), RGBAQ)
            self.write(register, XYZ2)
            vertices.append(fc.Vertex(screen_x, screen_y, colour, uv))
        if not left_out:
            self.primitives.append(fc.Primitive(kind, vertices, gouraud, blend_alpha, texture))

    def text(self):
        return "".join("%s %x %x\n" % (kind, *values) for kind, values in self.items)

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


def textured_sprite():
    """An 8 x 8 texture of coloured tiles, 8 pixels to a texel, drawn at 64 x 64 pixels."""
    colours = [(230, 40, 40), (40, 230, 40), (40, 40, 230), (230, 230, 40), (40, 230, 230), (230, 40, 230), (240, 240, 240), (120, 60, 20)]
    rows = [[colours[(row * 3 + column) % len(colours)] for column in range(8)] for row in range(8)]
    scene = Scene()
    scene.upload_texture(rows)
    texture = scene.select_texture(rows)
    scene.add("sprite", [(200, 100, (128, 128, 128), (0, 0)), (456, 356, (128, 128, 128), (8, 8))], texture=texture)
    return scene


def textured_triangle():
    """A 4 x 4 texture of coloured tiles on a triangle: the uv is interpolated between the vertices."""
    colours = [(230, 40, 40), (40, 230, 40), (40, 40, 230), (230, 230, 40), (40, 230, 230), (230, 40, 230), (240, 240, 240), (120, 60, 20)]
    rows = [[colours[(row * 3 + column) % len(colours)] for column in range(4)] for row in range(4)]
    scene = Scene()
    scene.upload_texture(rows)
    texture = scene.select_texture(rows)
    scene.add("triangle", [(120, 60, (128, 128, 128), (0, 0)), (440, 60, (128, 128, 128), (4, 0)), (120, 380, (128, 128, 128), (0, 4))],
              texture=texture)
    return scene


def palette_colours():
    return [((index * 37) % 256, (index * 91 + 40) % 256, (index * 17 + 200) % 256) for index in range(256)]


def palette_indices(size):
    return [[(row * size + column) * 11 % 256 for column in range(size)] for row in range(size)]


def palette_sprite():
    """A 16 x 16 texture of palette indices (a palette of 256 colours, entries 3 and 4 bits apart swapped in the memory) on a sprite."""
    scene = Scene()
    rows = scene.upload_palette_texture(palette_indices(16), palette_colours())
    texture = scene.select_palette_texture(rows)
    scene.add("sprite", [(160, 80, (128, 128, 128), (0, 0)), (480, 400, (128, 128, 128), (16, 16))], texture=texture)
    return scene


def palette_triangle():
    scene = Scene()
    rows = scene.upload_palette_texture(palette_indices(16), palette_colours())
    texture = scene.select_palette_texture(rows)
    scene.add("triangle", [(100, 60, (128, 128, 128), (0, 0)), (500, 60, (128, 128, 128), (16, 0)), (100, 380, (128, 128, 128), (0, 16))],
              texture=texture)
    return scene


SCENES = {"flat_triangle": flat_triangle, "sprite": sprite, "gouraud_triangle": gouraud_triangle,
          "overlapping_sprites": overlapping_sprites, "clipped_sprite": clipped_sprite, "blended_sprite": blended_sprite,
          "frame_fill": frame_fill, "low_resolution_frame_fill": low_resolution_frame_fill, "textured_sprite": textured_sprite,
          "textured_triangle": textured_triangle, "palette_sprite": palette_sprite, "palette_triangle": palette_triangle}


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

    def test_a_textured_sprite_shows_the_texture_the_game_uploaded(self):
        self.check_scene("textured_sprite")

    def test_a_textured_triangle_interpolates_the_uv(self):
        self.check_scene("textured_triangle")

    def test_an_eight_bit_texture_shows_the_colours_of_its_palette_on_a_sprite(self):
        self.check_scene("palette_sprite")

    def test_an_eight_bit_texture_shows_the_colours_of_its_palette_on_a_triangle(self):
        self.check_scene("palette_triangle")

    def test_an_opaque_fill_of_the_whole_frame_is_left_to_the_renderers_own_clear(self):
        self.check_scene("frame_fill")

    def test_the_same_fill_in_the_low_resolution_mode_is_left_out_too(self):
        self.check_scene("low_resolution_frame_fill")


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""port/tools/frame_compare.py: the reference rasteriser and the comparison the Sly 2 picture checks rely on."""

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))

import frame_compare as fc  # noqa: E402

WHITE = (255, 255, 255)


def frame_of(reference):
    """The frame a perfect renderer would make from a reference (RGBA bytes)."""
    return bytes(channel for row in reference.colour for pixel in row for channel in (*pixel, 255))


def shifted(frame, width, height, columns):
    rows = [frame[y * width * 4:(y + 1) * width * 4] for y in range(height)]
    return b"".join(row[columns * 4:] + row[:columns * 4] for row in rows)


class ReferenceTest(unittest.TestCase):
    def test_a_sprite_fills_its_box_and_leaves_the_rest_black(self):
        reference = fc.Reference(640, 448)
        reference.draw(fc.Primitive("sprite", [fc.Vertex(100, 50, WHITE), fc.Vertex(300, 200, WHITE)]))
        self.assertEqual(reference.colour[100][200], WHITE)
        self.assertEqual(reference.colour[100][50], (0, 0, 0))
        self.assertEqual(reference.colour[300][200], (0, 0, 0))

    def test_pixels_along_an_edge_are_left_out_of_the_comparison(self):
        reference = fc.Reference(640, 448)
        reference.draw(fc.Primitive("sprite", [fc.Vertex(100, 50, WHITE), fc.Vertex(300, 200, WHITE)]))
        self.assertFalse(reference.care[100][100])
        self.assertTrue(reference.care[100][200])

    def test_a_flat_triangle_takes_the_colour_of_its_last_vertex(self):
        reference = fc.Reference(640, 448)
        reference.draw(fc.Primitive("triangle", [fc.Vertex(0, 0, (1, 1, 1)), fc.Vertex(200, 0, (2, 2, 2)), fc.Vertex(0, 200, (9, 8, 7))]))
        self.assertEqual(reference.colour[20][20], (9, 8, 7))

    def test_a_gouraud_triangle_mixes_its_vertex_colours(self):
        reference = fc.Reference(640, 448)
        triangle = [fc.Vertex(0, 0, (255, 0, 0)), fc.Vertex(300, 0, (0, 255, 0)), fc.Vertex(0, 300, (0, 0, 255))]
        reference.draw(fc.Primitive("triangle", triangle, gouraud=True))
        red, green, blue = reference.colour[100][100]  # a third of the way to each corner
        self.assertTrue(all(abs(channel - 85) <= 2 for channel in (red, green, blue)), (red, green, blue))

    def test_half_alpha_mixes_halfway_with_what_is_under_it(self):
        reference = fc.Reference(640, 448)
        reference.draw(fc.Primitive("sprite", [fc.Vertex(0, 0, (0, 0, 200)), fc.Vertex(640, 448, (0, 0, 200))]))
        reference.draw(fc.Primitive("sprite", [fc.Vertex(0, 0, (200, 0, 0)), fc.Vertex(640, 448, (200, 0, 0))], alpha=0x40))
        self.assertEqual(reference.colour[100][100], (100, 0, 100))

    def test_a_textured_sprite_shows_the_nearest_texel_and_skips_texel_edges(self):
        texture = [[(255, 0, 0), (0, 255, 0)], [(0, 0, 255), (255, 255, 0)]]
        sprite = fc.Primitive("sprite", [fc.Vertex(100, 100, WHITE, uv=(0, 0)), fc.Vertex(180, 180, WHITE, uv=(2, 2))], texture=texture)
        reference = fc.Reference(640, 448)
        reference.draw(sprite)
        self.assertEqual(reference.colour[120][120], (255, 0, 0))   # upper left texel
        self.assertEqual(reference.colour[120][160], (0, 255, 0))   # upper right
        self.assertEqual(reference.colour[160][120], (0, 0, 255))   # lower left
        self.assertEqual(reference.colour[160][160], (255, 255, 0))
        self.assertFalse(reference.care[120][140])                  # the boundary between two texels

    def test_a_textured_triangle_interpolates_the_uv_across_the_triangle(self):
        texture = [[(255, 0, 0), (0, 255, 0)], [(0, 0, 255), (255, 255, 0)]]
        triangle = fc.Primitive("triangle", [fc.Vertex(100, 100, WHITE, uv=(0, 0)), fc.Vertex(260, 100, WHITE, uv=(2, 0)),
                                             fc.Vertex(100, 260, WHITE, uv=(0, 2))], texture=texture)
        reference = fc.Reference(640, 448)
        reference.draw(triangle)
        self.assertEqual(reference.colour[120][120], (255, 0, 0))   # upper left of the triangle
        self.assertEqual(reference.colour[120][200], (0, 255, 0))   # towards the second vertex
        self.assertEqual(reference.colour[200][120], (0, 0, 255))   # towards the third
        self.assertFalse(reference.care[120][180])                  # the boundary between two texels
        self.assertEqual(reference.colour[250][250], (0, 0, 0))     # outside the triangle's hypotenuse

    def test_the_scissor_box_clips_a_primitive(self):
        reference = fc.Reference(640, 448, scissor=(100, 100, 199, 199))
        reference.draw(fc.Primitive("sprite", [fc.Vertex(0, 0, WHITE), fc.Vertex(640, 448, WHITE)]))
        self.assertEqual(reference.colour[150][150], WHITE)
        self.assertEqual(reference.colour[50][150], (0, 0, 0))
        self.assertEqual(reference.colour[150][250], (0, 0, 0))

    def test_a_frame_twice_as_big_is_the_same_picture(self):
        small, big = fc.Reference(640, 448), fc.Reference(1280, 896)
        for reference in (small, big):
            reference.draw(fc.Primitive("sprite", [fc.Vertex(100, 50, WHITE), fc.Vertex(300, 200, WHITE)]))
        self.assertEqual(small.colour[100][200], big.colour[200][400])

    def test_a_vertex_is_a_12_4_coordinate_less_the_window_offset(self):
        self.assertEqual(fc.screen(27648 + 16 * 100 + 8, 27648), 100.5)


class ComparisonTest(unittest.TestCase):
    def reference(self):
        reference = fc.Reference(640, 448)
        reference.draw(fc.Primitive("sprite", [fc.Vertex(100, 50, WHITE), fc.Vertex(300, 200, WHITE)]))
        return reference

    def test_the_frame_a_perfect_renderer_makes_agrees(self):
        reference = self.reference()
        self.assertTrue(fc.compare(reference, frame_of(reference)).ok)

    def test_a_picture_drawn_in_the_wrong_place_is_caught_and_located(self):
        reference = self.reference()
        comparison = fc.compare(reference, shifted(frame_of(reference), 640, 448, 40))
        self.assertFalse(comparison.ok)
        self.assertIn("differ", comparison.describe())
        x0, _, x1, _ = comparison.bounds
        self.assertLess(x0, 100)
        self.assertGreater(x1, 250)

    def test_a_wrong_colour_is_caught_beyond_the_tolerance_only(self):
        reference = self.reference()
        frame = bytearray(frame_of(reference))
        index = (100 * 640 + 200) * 4
        frame[index] -= 3
        self.assertTrue(fc.compare(reference, bytes(frame)).ok)
        frame[index] -= 2
        self.assertFalse(fc.compare(reference, bytes(frame)).ok)


class FilesTest(unittest.TestCase):
    def test_a_frame_file_round_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame"
            path.write_bytes(b"2 1\n" + bytes(range(8)))
            self.assertEqual(fc.read_frame_file(path), (2, 1, bytes(range(8))))

    def test_a_png_decodes_to_the_pixels_it_was_given(self):
        data = fc.png_bytes(2, 1, [[(1, 2, 3), (4, 5, 6)]])
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        position, idat = 8, b""
        while position < len(data):
            (length,) = struct.unpack(">I", data[position:position + 4])
            if data[position + 4:position + 8] == b"IDAT":
                idat += data[position + 8:position + 8 + length]
            position += 12 + length
        self.assertEqual(zlib.decompress(idat), b"\x00" + bytes([1, 2, 3, 4, 5, 6]))

    def test_a_failed_comparison_writes_three_pictures(self):
        reference = fc.Reference(640, 448)
        reference.draw(fc.Primitive("sprite", [fc.Vertex(100, 50, WHITE), fc.Vertex(300, 200, WHITE)]))
        frame = bytes(640 * 448 * 4)
        comparison = fc.compare(reference, frame)
        with tempfile.TemporaryDirectory() as directory:
            paths = fc.write_artifacts(directory, "scene", reference, frame, comparison)
            self.assertEqual([Path(path).name for path in paths], ["scene-actual.png", "scene-expected.png", "scene-diff.png"])
            self.assertTrue(all(Path(path).stat().st_size > 0 for path in paths))


if __name__ == "__main__":
    unittest.main()

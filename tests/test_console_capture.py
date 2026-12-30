# SPDX-License-Identifier: AGPL-3.0-or-later
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "port" / "tools"))
import console_capture  # noqa: E402

CONSOLE = """play: read 1 task 1664 open, job -1
capture: frame 60, read 11, sample 0
play: read 700 task 1668 open, job -1
capture: frame 600, read 650, sample 0
capture: frame 780, read 750, sample 0
"""
PORT = """play: read 4 task 1664 open, job -1
play: picture /films/0001.ppm at read 20
play: read 550 task 1668 open, job -1, after 1664
play: picture /films/0009.ppm at read 560
play: picture /films/0010.ppm at read 610
"""


def png(filters, rows, colours):
    """A picture whose rows are stored as given, each under its filter."""
    size = 3 if colours == 2 else 4
    header = struct.pack(">IIBBBBB", len(rows[0]) // size, len(rows), 8, colours, 0, 0, 0)
    body = zlib.compress(b"".join(bytes([kind]) + row for kind, row in zip(filters, rows)))
    chunks = [(b"IHDR", header), (b"IDAT", body), (b"IEND", b"")]
    return b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(data)) + kind + data + b"\0\0\0\0" for kind, data in chunks)


class Additions(unittest.TestCase):
    def test_a_line_is_added_once(self):
        once = console_capture.with_addition("a\nb\nc", "b", "after", "new")
        self.assertEqual((once, console_capture.with_addition(once, "b", "after", "new")), ("a\nb\nnew\nc", "a\nb\nnew\nc"))

    def test_a_changed_source_is_reported(self):
        with self.assertRaises(SystemExit):
            console_capture.with_addition("a\nc", "b", "before", "new")

    def test_the_paths_come_from_the_readme(self):
        with tempfile.TemporaryDirectory() as directory:
            readme = Path(directory) / "README.md"
            readme.write_text("- Disc: `x.iso`\n- BIOS: `/somewhere/bios` (set `[Folders] Bios` to it)\n")
            self.assertEqual(console_capture.documented_path("BIOS", readme), Path("/somewhere/bios"))


class Moments(unittest.TestCase):
    def pairs(self):
        return console_capture.pairs_of(console_capture.moments_of(CONSOLE), console_capture.moments_of(PORT))

    def test_a_moment_counts_from_the_task_that_opened_last(self):
        self.assertIn((1668, 50, "picture-000780.png", "/films/0010.ppm"), self.pairs())

    def test_a_moment_the_port_has_left_behind_has_no_pair(self):
        self.assertNotIn("picture-000600.png", [console for _, _, console, _ in self.pairs()])


class Pictures(unittest.TestCase):
    def test_every_filter_is_undone(self):
        rows = [bytes([10, 20, 30, 1, 1, 1])] * 5
        expected = [bytes([10, 20, 30, 1, 1, 1]), bytes([10, 20, 30, 11, 21, 31]), bytes([20, 40, 60, 12, 22, 32]),
                    bytes([20, 40, 60, 17, 32, 47]), bytes([30, 60, 90, 31, 61, 91])]
        self.assertEqual(console_capture.read_png(png(range(5), rows, 2)), (2, 5, expected))

    def test_alpha_is_left_out(self):
        self.assertEqual(console_capture.read_png(png([0], [bytes([1, 2, 3, 255, 4, 5, 6, 0])], 6)), (2, 1, [bytes([1, 2, 3, 4, 5, 6])]))

    def test_a_written_picture_reads_back(self):
        rows = [bytes(range(6)), bytes(range(6, 12))]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "picture.png"
            console_capture.write_png(path, rows)
            self.assertEqual(console_capture.read_png(path.read_bytes()), (2, 2, rows))


if __name__ == "__main__":
    unittest.main()

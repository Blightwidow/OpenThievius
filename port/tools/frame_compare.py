# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reference rasteriser for the graphics synthesizer's simplest draws, and a frame comparison, for the Sly 2 picture checks.

The reference is written from the public hardware description, not from the port's renderer, so a picture that disagrees with it
points at a bug in one or the other and not at a copy of the same mistake. It draws flat and Gouraud triangles and sprites with
the chip's rules for a pixel (the sample is the pixel's centre, a vertex is a 12.4 fixed point coordinate less the window offset,
the scissor box clips, alpha blends as (source - destination) * alpha / 128 + destination). Pixels within a short distance of a
primitive's edge are left out of the comparison, because a rasteriser's rule for a pixel an edge crosses is not worth pinning.

Frames are RGBA bytes, top row first, as `read_frame` of port/sly2/host/display_window gives them. Standard library only.
"""

import struct
import zlib
from pathlib import Path

PICTURE_WIDTH = 640
PICTURE_HEIGHT = 448
EDGE_BAND = 0.75  # picture pixels either side of an edge that the comparison skips


class Vertex:
    def __init__(self, x, y, colour, uv=None):
        self.x = x  # picture pixels, floating point
        self.y = y
        self.colour = colour  # (red, green, blue)
        self.uv = uv  # (u, v) in texels, floating point, when the primitive is textured


class Primitive:
    """kind: 'triangle' or 'sprite'. A sprite has two vertices (the corners), a triangle three. alpha is None for no blending.
    texture: for a textured primitive (a sprite, or a triangle whose uv is interpolated affinely: no perspective), rows of (red, green, blue) texels sampled nearest and used as they are (decal); each vertex
    then carries its uv."""

    def __init__(self, kind, vertices, gouraud=False, alpha=None, texture=None):
        assert kind in ("triangle", "sprite")
        self.kind = kind
        self.vertices = vertices
        self.gouraud = gouraud
        self.alpha = alpha
        self.texture = texture


def screen(vertex_register, offset):
    """The picture coordinate of a vertex's 12.4 fixed point coordinate under the window offset (also 12.4)."""
    return (vertex_register - offset) / 16.0


class Reference:
    """The expected frame: a colour per pixel and whether the comparison cares about that pixel."""

    def __init__(self, width, height, scissor=(0, 0, PICTURE_WIDTH - 1, PICTURE_HEIGHT - 1)):
        self.width = width
        self.height = height
        self.scale = width / PICTURE_WIDTH
        self.scissor = scissor
        self.colour = [[(0, 0, 0)] * width for _ in range(height)]
        self.care = [[True] * width for _ in range(height)]

    def draw(self, primitive):
        margin = EDGE_BAND + 1
        first_x = max(0, int((min(vertex.x for vertex in primitive.vertices) - margin) * self.scale))
        last_x = min(self.width - 1, int((max(vertex.x for vertex in primitive.vertices) + margin) * self.scale))
        first_y = max(0, int((min(vertex.y for vertex in primitive.vertices) - margin) * self.scale))
        last_y = min(self.height - 1, int((max(vertex.y for vertex in primitive.vertices) + margin) * self.scale))
        for pixel_y in range(first_y, last_y + 1):
            v = (pixel_y + 0.5) / self.scale
            if not self.scissor[1] <= v < self.scissor[3] + 1:
                continue
            for pixel_x in range(first_x, last_x + 1):
                u = (pixel_x + 0.5) / self.scale
                if not self.scissor[0] <= u < self.scissor[2] + 1:
                    continue
                result = self.sample(primitive, u, v)
                if result is None:
                    continue
                inside, near_edge, source = result
                if near_edge:
                    self.care[pixel_y][pixel_x] = False
                if inside:
                    self.colour[pixel_y][pixel_x] = blend(source, self.colour[pixel_y][pixel_x], primitive.alpha)

    def texel(self, primitive, u, v):
        """The nearest texel of a textured sprite at a picture position, and whether the position is within the band of a texel's edge."""
        first, second = primitive.vertices
        fraction_x = (u - first.x) / (second.x - first.x)
        fraction_y = (v - first.y) / (second.y - first.y)
        texture_u = first.uv[0] + fraction_x * (second.uv[0] - first.uv[0])
        texture_v = first.uv[1] + fraction_y * (second.uv[1] - first.uv[1])
        height, width = len(primitive.texture), len(primitive.texture[0])
        column = min(max(int(texture_u // 1), 0), width - 1)
        row = min(max(int(texture_v // 1), 0), height - 1)
        pixels_x = abs((second.x - first.x) / (second.uv[0] - first.uv[0]))
        pixels_y = abs((second.y - first.y) / (second.uv[1] - first.uv[1]))
        near = (min(texture_u % 1, 1 - texture_u % 1) * pixels_x <= EDGE_BAND
                or min(texture_v % 1, 1 - texture_v % 1) * pixels_y <= EDGE_BAND)
        return primitive.texture[row][column], near

    @staticmethod
    def barycentric(vertices, u, v):
        a, b, c = vertices
        area = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)
        return [((second.x - first.x) * (v - first.y) - (second.y - first.y) * (u - first.x)) / area
                for first, second in ((b, c), (c, a), (a, b))]

    def triangle_texel(self, primitive, u, v):
        """The nearest texel of a textured triangle at a picture position (uv interpolated affinely between the vertices), and whether
        the position is within the band of a texel's edge."""
        def coordinates(at_u, at_v):
            weights = self.barycentric(primitive.vertices, at_u, at_v)
            return [sum(weight * vertex.uv[axis] for weight, vertex in zip(weights, primitive.vertices)) for axis in (0, 1)]

        texture_u, texture_v = coordinates(u, v)
        step_u, step_v = coordinates(u + 1, v), coordinates(u, v + 1)
        height, width = len(primitive.texture), len(primitive.texture[0])
        column = min(max(int(texture_u // 1), 0), width - 1)
        row = min(max(int(texture_v // 1), 0), height - 1)
        near = False
        for axis, position in ((0, texture_u), (1, texture_v)):
            texels_per_pixel = max(abs(step_u[axis] - position), abs(step_v[axis] - position), 1e-9)
            if min(position % 1, 1 - position % 1) / texels_per_pixel <= EDGE_BAND:
                near = True
        return primitive.texture[row][column], near

    def sample(self, primitive, u, v):
        if primitive.kind == "sprite":
            first, second = primitive.vertices
            left, right = sorted((first.x, second.x))
            top, bottom = sorted((first.y, second.y))
            distance = min(abs(u - left), abs(u - right), abs(v - top), abs(v - bottom))
            inside = left <= u < right and top <= v < bottom
            if not inside and distance > EDGE_BAND:
                return None
            near = distance <= EDGE_BAND
            if primitive.texture is not None and inside:
                colour, near_texel = self.texel(primitive, u, v)
                return inside, near or near_texel, colour
            return inside, near, second.colour  # a sprite takes the colour of its second vertex
        a, b, c = primitive.vertices
        area = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)
        if area == 0:
            return None
        weights = []
        distances = []
        for first, second, third in ((b, c, a), (c, a, b), (a, b, c)):
            edge = (second.x - first.x) * (v - first.y) - (second.y - first.y) * (u - first.x)
            length = ((second.x - first.x) ** 2 + (second.y - first.y) ** 2) ** 0.5
            weights.append(edge / area)
            distances.append(abs(edge) / length)
        inside = all(weight >= 0 for weight in weights)
        near = min(distances) <= EDGE_BAND
        if not inside and not near:
            return None
        if primitive.texture is not None and inside:
            colour, near_texel = self.triangle_texel(primitive, u, v)
            return inside, near or near_texel, colour
        if primitive.gouraud:
            source = tuple(sum(weights[index] * vertex.colour[channel] for index, vertex in enumerate((a, b, c))) for channel in range(3))
        else:
            source = c.colour  # a flat triangle takes the colour of its last vertex
        return inside, near, source


def blend(source, destination, alpha):
    if alpha is None:
        return tuple(int(round(channel)) for channel in source)
    return tuple(int(round(d + (s - d) * alpha / 128.0)) for s, d in zip(source, destination))


class Comparison:
    def __init__(self, mismatches, compared, bounds):
        self.mismatches = mismatches  # [(x, y, expected, actual)]
        self.compared = compared
        self.bounds = bounds

    @property
    def ok(self):
        return not self.mismatches

    def describe(self, limit=6):
        if self.ok:
            return "%d pixels compared, all agree" % self.compared
        x0, y0, x1, y1 = self.bounds
        lines = ["%d of %d compared pixels differ, within (%d,%d)-(%d,%d)" % (len(self.mismatches), self.compared, x0, y0, x1, y1)]
        for x, y, expected, actual in self.mismatches[:limit]:
            lines.append("  (%d,%d) expected %s got %s" % (x, y, expected, actual[:3]))
        return "\n".join(lines)


def compare(reference, frame_rgba, tolerance=3):
    """Compare a frame (RGBA bytes, top row first) with the reference over the pixels the reference cares about."""
    width, height = reference.width, reference.height
    assert len(frame_rgba) == width * height * 4, "frame is %d bytes, expected %d" % (len(frame_rgba), width * height * 4)
    mismatches = []
    compared = 0
    for y in range(height):
        row = frame_rgba[y * width * 4:(y + 1) * width * 4]
        for x in range(width):
            if not reference.care[y][x]:
                continue
            compared += 1
            actual = tuple(row[x * 4:x * 4 + 4])
            expected = reference.colour[y][x]
            if max(abs(a - e) for a, e in zip(actual[:3], expected)) > tolerance:
                mismatches.append((x, y, expected, actual))
    bounds = None
    if mismatches:
        xs = [m[0] for m in mismatches]
        ys = [m[1] for m in mismatches]
        bounds = (min(xs), min(ys), max(xs), max(ys))
    return Comparison(mismatches, compared, bounds)


def read_frame_file(path):
    """The program's frame dump: a text line 'width height', then the RGBA bytes."""
    with open(path, "rb") as handle:
        header = handle.readline().split()
        width, height = int(header[0]), int(header[1])
        data = handle.read()
    return width, height, data


def png_bytes(width, height, rgb_rows):
    """An 8-bit RGB PNG of rows of (red, green, blue) tuples."""
    raw = b"".join(b"\x00" + bytes(channel for pixel in row for channel in pixel) for row in rgb_rows)

    def chunk(kind, payload):
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def write_artifacts(directory, name, reference, frame_rgba, comparison):
    """Three PNGs for a failed comparison: the frame, the reference (skipped pixels grey) and the differences in red."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    width, height = reference.width, reference.height
    actual = [[tuple(frame_rgba[(y * width + x) * 4:(y * width + x) * 4 + 3]) for x in range(width)] for y in range(height)]
    expected = [[reference.colour[y][x] if reference.care[y][x] else (96, 96, 96) for x in range(width)] for y in range(height)]
    differences = [[(40, 40, 40) for _ in range(width)] for _ in range(height)]
    for x, y, _, _ in comparison.mismatches:
        differences[y][x] = (255, 0, 0)
    paths = []
    for suffix, rows in (("actual", actual), ("expected", expected), ("diff", differences)):
        path = directory / ("%s-%s.png" % (name, suffix))
        path.write_bytes(png_bytes(width, height, rows))
        paths.append(str(path))
    return paths

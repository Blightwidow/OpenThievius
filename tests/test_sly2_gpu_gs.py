# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for the GS on the graphics card (port/sly2/host/gpu_gs.cpp): the same packets, made here, give the picture the software GS draws."""

import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"

DRIVER = r"""
#include <SDL3/SDL.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include "gpu_gs.h"
#include "texture_files.h"
#include "common/crash.h"
#include "renderer/texture_pack.h"
namespace openrac::crash { const char *report(const char *, Kind) { return nullptr; } }
#include "renderer/gl.h"
#include "renderer/program_cache.h"
namespace openrac::renderer::program_cache { void reset() {} }
using namespace sly2::host;
namespace gs = openrac::renderer::gs;
using Write = std::function<void(std::uint8_t, std::uint64_t)>;

static Write g;
static std::uint64_t xyz(int x, int y, std::uint32_t z) { return std::uint64_t(x) | std::uint64_t(y) << 16 | std::uint64_t(z) << 32; }
static std::uint64_t alpha(int a, int b, int c, int d, int fix = 0) { return a | b << 2 | c << 4 | d << 6 | std::uint64_t(fix) << 32; }
static std::uint64_t test(int ate, int atst, int aref, int afail, int date, int datm, int ztst) {
    return ate | atst << 1 | aref << 4 | afail << 12 | date << 14 | datm << 15 | 1 << 16 | ztst << 17;
}
static std::uint64_t tex0(int block, int width, int psm, int tw, int th, int function, int cbp = 0) {
    return std::uint64_t(block) | std::uint64_t(width) << 14 | std::uint64_t(psm) << 20 | std::uint64_t(tw) << 26 | std::uint64_t(th) << 30 | std::uint64_t(1) << 34 |
           std::uint64_t(function) << 35 | std::uint64_t(cbp) << 37 | std::uint64_t(1) << 61;
}
static void frame(std::uint32_t mask = 0, int psm = 0) { g(gs::kFrame1, std::uint64_t(8) << 16 | std::uint64_t(psm) << 24 | std::uint64_t(mask) << 32); }
static void depth(bool writes) { g(gs::kZbuf1, 0xE00 / 32 | std::uint64_t(writes ? 0 : 1) << 32); }
static void sprite(int x0, int y0, int x1, int y1, std::uint32_t z, std::uint32_t colour, int prim = 6) {
    g(gs::kPrim, prim);
    g(gs::kRgbaq, colour | std::uint64_t(0x3F800000) << 32);
    g(gs::kXyz2, xyz(x0 * 16, y0 * 16, z));
    g(gs::kXyz2, xyz(x1 * 16, y1 * 16, z));
}
static void triangle(int x0, int y0, int x1, int y1, int x2, int y2, std::uint32_t z, std::uint32_t a, std::uint32_t b, std::uint32_t c, int prim = 3 | 8) {
    g(gs::kPrim, prim);
    const std::uint32_t colours[3] = {a, b, c};
    const int x[3] = {x0, x1, x2}, y[3] = {y0, y1, y2};
    for (int index = 0; index < 3; ++index) {
        g(gs::kRgbaq, colours[index] | std::uint64_t(0x3F800000) << 32);
        g(gs::kXyz2, xyz(x[index], y[index], z));
    }
}
static void textured(int x0, int y0, int x1, int y1, int u0, int v0, int u1, int v1, int prim) {  // corners in pixels, texels in sixteenths
    g(gs::kPrim, prim);
    g(gs::kRgbaq, 0x80808080u);
    g(gs::kUv, std::uint64_t(u0) | std::uint64_t(v0) << 16);
    g(gs::kXyz2, xyz(x0 * 16, y0 * 16, 500));
    g(gs::kUv, std::uint64_t(u1) | std::uint64_t(v1) << 16);
    g(gs::kXyz2, xyz(x1 * 16, y1 * 16, 500));
}
static void upload(int block, int width, int psm, int columns, int lines, const std::function<std::uint32_t(int, int)>& texel) {
    g(gs::kBitbltbuf, std::uint64_t(block) << 32 | std::uint64_t(width) << 48 | std::uint64_t(psm) << 56);
    g(gs::kTrxpos, 0);
    g(gs::kTrxreg, std::uint64_t(columns) | std::uint64_t(lines) << 32);
    g(gs::kTrxdir, 0);
    for (int y = 0; y < lines; ++y)
        for (int x = 0; x < columns; x += 2) g(gs::kHwreg, texel(x, y) | std::uint64_t(texel(x + 1, y)) << 32);
}
static void begin() {
    g(gs::kPrmodecont, 1);
    g(gs::kColclamp, 1);
    g(gs::kXyoffset1, 0);
    g(gs::kScissor1, std::uint64_t(511) << 16 | std::uint64_t(223) << 48);
    g(gs::kTest1, test(0, 0, 0, 0, 0, 0, 1));
    g(gs::kTexa, 0x80 | std::uint64_t(0x80) << 32);
    frame();
    depth(true);
    sprite(0, 0, 512, 224, 0, 0x40302010);
}
static std::uint32_t pattern(int x, int y) { return (x * 7 & 255) | (y * 5 & 255) << 8 | ((x ^ y) * 9 & 255) << 16 | std::uint32_t((x + y) * 4 & 255) << 24; }
constexpr int kBlend = 64, kTexture = 16, kTexels = 256;

static const std::map<std::string, std::function<void()>> kPictures = {
    {"triangles", [] { triangle(100, 90, 4000, 700, 900, 3100, 900, 0x80FF0000, 0x8000FF00, 0x800000FF); triangle(0, 0, 8000, 40, 7000, 3500, 400, 0x80FFFFFF, 0x80202020, 0x80804000); }},
    {"shared edges", [] {
        g(gs::kAlpha1, alpha(0, 2, 2, 1, 0x40));  // twice drawn or left out would show
        triangle(163, 161, 5003, 807, 1207, 3301, 9, 0x80808080, 0x80808080, 0x80808080, 3 | kBlend);
        triangle(5003, 807, 1207, 3301, 6111, 3407, 9, 0x80808080, 0x80808080, 0x80808080, 3 | kBlend);
    }},
    {"depth", [] {
        g(gs::kTest1, test(0, 0, 0, 0, 0, 0, 2));
        sprite(10, 10, 200, 100, 500, 0x80FF0000); sprite(100, 50, 300, 150, 400, 0x8000FF00); sprite(150, 20, 250, 90, 500, 0x800000FF);
    }},
    {"failed alpha test", [] {
        g(gs::kTest1, test(1, 5, 0x7E, 1, 0, 0, 3));  // a pixel that fails writes the frame and not the depth
        g(gs::kAlpha1, alpha(0, 1, 0, 1));
        triangle(160, 160, 4800, 320, 480, 3200, 700, 0x00FF00FF, 0xFFFF00FF, 0x80FF00FF, 3 | 8 | kBlend);
        g(gs::kTest1, test(0, 0, 0, 0, 0, 0, 3));
        sprite(0, 0, 400, 200, 600, 0x8000FFFF);
    }},
    {"texture", [] {
        upload(0x2000, 1, 0, 64, 64, [](int x, int y) { return std::uint32_t(x * 4) | std::uint32_t(y * 4) << 8 | std::uint32_t(x * 2 + y) << 16 | 0x80000000u; });
        g(gs::kTex0_1, tex0(0x2000, 1, 0, 6, 6, 0));
        g(gs::kTex1_1, 0);
        textured(20, 20, 84, 84, 0, 0, 1024, 1024, 6 | kTexture | kTexels);
        g(gs::kTex1_1, 1 << 5 | 1 << 6);
        textured(100, 20, 300, 190, 8, 8, 1000, 1000, 6 | kTexture | kTexels);
    }},
    {"wrapping sum", [] {
        sprite(0, 0, 512, 224, 0, 0x80000000);
        frame(0xFFFF00FF);
        depth(false);
        g(gs::kColclamp, 0);
        g(gs::kTest1, test(0, 0, 0, 0, 0, 0, 1));
        g(gs::kAlpha1, alpha(2, 0, 2, 1, 0x80));  // takes away: below 0 it goes on from 255
        triangle(160, 160, 4800, 320, 480, 3200, 9, 0x80000200, 0x80000200, 0x80000200, 3 | kBlend);
        triangle(1160, 160, 4800, 1320, 480, 2200, 9, 0x80000200, 0x80000200, 0x80000200, 3 | kBlend);
        g(gs::kAlpha1, alpha(0, 2, 2, 1, 0x80));
        triangle(160, 1160, 5800, 320, 1480, 2900, 9, 0x80000200, 0x80000200, 0x80000200, 3 | kBlend);
    }},
    {"single bits", [] {
        sprite(0, 0, 256, 224, 0, 0x8000C000);
        frame(0xFFFFFEFF);
        g(gs::kColclamp, 0);
        g(gs::kAlpha1, alpha(1, 2, 2, 2, 2));
        sprite(0, 0, 512, 224, 0, 0x80000000, 6 | kBlend);
    }},
    {"destination alpha", [] {
        sprite(100, 50, 300, 150, 0, 0xC0204060);
        g(gs::kTest1, test(0, 0, 0, 0, 1, 0, 1));
        g(gs::kAlpha1, alpha(0, 2, 2, 1, 0x40));  // each pixel once: what is drawn closes it
        triangle(160, 160, 4800, 320, 480, 3200, 9, 0x80808080, 0x80808080, 0x80808080, 3 | kBlend);
        triangle(1160, 160, 4800, 1320, 480, 2200, 9, 0x80808080, 0x80808080, 0x80808080, 3 | kBlend);
    }},
    {"halves", [] {
        triangle(100, 90, 8000, 700, 900, 3500, 900, 0x80FF0000, 0x20C0FF00, 0xF03000FF);
        g(gs::kTexa, std::uint64_t(0x80) << 32);  // the top bit stays what it is
        frame(0x00003FFF, 2);  // green to alpha: 16-bit pixels, those of a word's low half drawn over those of its high half
        g(gs::kScissor1, std::uint64_t(511) << 16 | std::uint64_t(447) << 48);
        g(gs::kTex0_1, tex0(0, 8, 2, 9, 9, 0));
        g(gs::kTex1_1, 0);
        for (int x = 8; x < 512; x += 16) textured(x, 0, x + 8, 448, (x - 8) * 16 + 8, 8, x * 16 + 8, 448 * 16 + 8, 6 | kTexture | kTexels);
    }},
    {"palette of alpha", [] {
        triangle(100, 90, 8000, 700, 900, 3500, 900, 0x80FF0000, 0x20C0FF00, 0xF03000FF);
        upload(0x3000, 1, 0, 16, 16, [](int x, int y) { return pattern(x * 3, y * 11); });
        g(gs::kTex0_1, tex0(0, 8, 0x1B, 9, 8, 0, 0x3000));
        g(gs::kTex1_1, 0);
        for (int x = 0; x < 512; x += 32) textured(x, 0, x + 32, 224, x * 16 + 8, 8, x * 16 + 520, 224 * 16 + 8, 6 | kTexture | kTexels);
    }},
    {"transfer into the frame", [] {
        sprite(0, 0, 512, 224, 0, 0x80112233);
        upload(0, 8, 0, 128, 64, pattern);
        sprite(60, 30, 90, 50, 0, 0x80FFFFFF);
    }},
};

int main(int argument_count, char **arguments) {
    SDL_Init(SDL_INIT_VIDEO);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION, 4);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION, 1);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK, SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *window = SDL_CreateWindow("test", 64, 64, SDL_WINDOW_OPENGL | SDL_WINDOW_HIDDEN);
    if (window == nullptr || SDL_GL_CreateContext(window) == nullptr) return 77;
    std::string error;
    if (!openrac::gl::load((openrac::gl::GetProcAddress)SDL_GL_GetProcAddress, error)) return 77;
    namespace texture_pack = openrac::renderer::texture_pack;
    const bool with_folders = argument_count >= 4;  // scale, pack, dump: the textured picture alone
    const bool late = argument_count == 5;          // and the pack is read only once a texture asks for it
    if (with_folders) use_texture_folders(arguments[2], arguments[3], !late);
    if (!late) texture_pack::wait_idle();
    for (const auto &[name, picture] : kPictures) {
        if (with_folders && name != "texture") continue;
        GpuGs card;
        if (!card.open((GpuGs::GetProcedure)SDL_GL_GetProcAddress, atoi(arguments[1]), error)) { puts(error.c_str()); return 1; }
        SoftwareGs reference, front;
        front.set_drawer(&card);
        g = [&](std::uint8_t address, std::uint64_t value) { reference.write_register(address, value); front.write_register(address, value); };
        begin();
        picture();
        front.draw_queued();
        card.show(front, 0, 8, 0, 0, 0, 512, 224);
        card.play();
        if (late) {  // drawn once with the originals; drawn again with what has been read since
            std::vector<std::uint8_t> first;
            int first_width = 0, first_height = 0;
            if (!card.read_picture(first, first_width, first_height)) return 1;
            const std::uint8_t *pixel = &first[(std::size_t(50) * first_width / 512 * first_width + std::size_t(50) * first_width / 512) * 4];
            printf("%d %d %d\n", pixel[0], pixel[1], pixel[2]);
            texture_pack::wait_idle();
            picture();
            front.draw_queued();
            card.show(front, 0, 8, 0, 0, 0, 512, 224);
            card.play();
        }
        std::vector<std::uint8_t> drawn;
        int width = 0, height = 0, wrong = 0;
        if (!card.read_picture(drawn, width, height)) return 1;
        const int scale = width / 512;
        if (with_folders) {
            for (const auto &[x, y] : {std::pair{50, 50}, std::pair{200, 100}}) {
                const std::uint8_t *pixel = &drawn[(std::size_t(y) * scale * width + std::size_t(x) * scale) * 4];
                printf("%d %d %d\n", pixel[0], pixel[1], pixel[2]);
            }
            continue;
        }
        for (int y = 0; y < 224; ++y) {
            for (int x = 0; x < 512; ++x) {
                const std::uint32_t right = reference.peek(0, 8, 0, x, y);
                const std::uint8_t *pixel = &drawn[(std::size_t(y) * scale * width + std::size_t(x) * scale) * 4];
                bool same = true;
                for (int channel = 0; channel < 4; ++channel) same &= std::abs(int(pixel[channel]) - int(right >> (channel * 8) & 255)) <= 4;
                wrong += !same;
            }
        }
        printf("%s: %d\n", name.c_str(), wrong);
    }
}
"""


def solid_png(side, colour):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", side, side, 8, 6, 0, 0, 0)
    rows = (b"\0" + bytes(colour) * side) * side
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


@unittest.skipUnless(shutil.which("clang++") and shutil.which("pkg-config") and subprocess.run(["pkg-config", "--exists", "sdl3"]).returncode == 0, "needs clang++ and SDL3")
class GpuGsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        build = Path(cls.directory.name)
        (build / "driver.cpp").write_text(DRIVER)
        sdl = subprocess.run(["pkg-config", "--cflags", "--libs", "sdl3"], capture_output=True, text=True, check=True).stdout.split()
        port = ROOT / "port"
        subprocess.run(["clang++", "-std=c++20", "-O1", "-w", "-ffp-contract=off", "-I", str(HOST), "-I", str(port), "-I", str(port / "common"), str(build / "driver.cpp"),
                        *(str(path) for path in (HOST / "gpu_gs.cpp", HOST / "software_gs.cpp", HOST / "texture_check.cpp", port / "common" / "parallel.cpp", port / "common" / "env.cpp",
                                                 port / "common" / "log.cpp", port / "renderer" / "texture_pack.cpp",
                                                 port / "renderer" / "gl.cpp", HOST / "texture_files.cpp")), *sdl, "-o", str(build / "driver")], check=True)
        cls.wrong = {}
        for scale in (1, 3):
            done = subprocess.run([str(build / "driver"), str(scale)], capture_output=True, text=True, timeout=120)
            if done.returncode == 77:
                raise unittest.SkipTest("needs OpenGL 4.1")
            assert done.returncode == 0, done.stdout + done.stderr
            cls.wrong[scale] = {name: int(count) for name, count in (line.rsplit(": ", 1) for line in done.stdout.splitlines())}
        cls.driver = build / "driver"

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_the_picture_is_the_software_gs_s(self):
        for name, wrong in self.wrong[1].items():
            with self.subTest(name):
                # of 114688: pixels right on an edge, and with a palette those whose index is rounded to the next one
                self.assertLessEqual(wrong, 200 if name == "palette of alpha" else 30)

    def pixels_with(self, pack, dump, *more):
        done = subprocess.run([str(self.driver), "3", str(pack), str(dump), *more], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return [tuple(map(int, line.split())) for line in done.stdout.splitlines()]

    def test_a_pack_s_picture_of_any_size_takes_the_place_of_a_dumped_texture(self):
        with tempfile.TemporaryDirectory() as directory:
            pack, dump = Path(directory) / "pack", Path(directory) / "dump"
            pack.mkdir()
            original = self.pixels_with("", dump)
            names = [path.name for path in dump.glob("*.png")]
            if not names:
                self.skipTest("needs SDL 3.4 for PNG files")
            self.assertEqual(len(names), 1)
            (pack / names[0]).write_bytes(solid_png(256, (255, 0, 0, 128)))
            self.assertNotEqual(original, [(255, 0, 0)] * 2)
            self.assertEqual(self.pixels_with(pack, ""), [(255, 0, 0)] * 2)
            # not read ahead: the original is drawn while the reader thread reads, and the pack's picture after
            self.assertEqual(self.pixels_with(pack, "", "late"), [original[0], (255, 0, 0), (255, 0, 0)])

    def test_at_three_times_the_size_it_is_the_same_picture(self):
        for name, wrong in self.wrong[3].items():
            if name == "texture":  # finer than the console's: other pixels of the pattern
                continue
            with self.subTest(name):
                self.assertLessEqual(wrong, 600)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The first picture the game's own code draws on the host: its start-up progress bar.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp), clang and SDL3 (pkg-config). After the game's StartupDma and
StartupGs, the game's CProg::Draw builds the bar with its own GIFS and FillScreenRect (two rectangles, the part done and the part
left, 6.6 lines tall near the bottom of the 512 x 224 field the game draws in), sends the chain with its BlastAqwGifsBothFrames, and the
host's DMA device, GIF bridge and direct renderer put it in a hidden window. The picture is compared with the rectangles the game's
formulas give (port/tools/frame_compare.py): where the sprites are, from the game's fixed-point vertices and the display's scale
(a 512 x 224 field onto the 640 x 448 picture: 1.25 across, 2 down), and in what colour.

CProg::Draw only draws; the game decides when (StartupAll's loop calls SetRemain between the start-up steps).
"""

import os
import shutil
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "port" / "tools"))

import frame_compare as fc  # noqa: E402
import sly2_window_build as build_tools  # noqa: E402

UNITS = build_tools.GS_STARTUP_UNITS + [
    "prog/Draw__5CProg.cpp", "game/OnGameLoad_file.cpp", "util/RadNormalize_file.cpp",
]

# retail's FillScreenRect is defined in the decompilation as FillScreenRectImpl (game/OnGameLoad_file.cpp), a C++ name the report cannot match
ALIASES = (("FillScreenRect__FP4RGBAP4GIFSffff", "_Z18FillScreenRectImplP4RGBAP4GIFSffff"),)

PROGRAM = build_tools.GS_DATA_ALIASES + r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <string>
#include "display_driver.h"
#include "display_window.h"
#include "dma_address.h"
#include "gs_bridge.h"
#include "kernel.h"
#include "mmio.h"
#include "openrac/native_gs.h"
#include "renderer/renderer.h"
#include "sly2_host_mmio.h"

extern "C" void sly1_native_trace_texture_lookup(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) {}
struct NativeSlyTextureRecords;
extern "C" int sly1_native_get_texture_records(uint32_t, uint32_t, uint32_t, NativeSlyTextureRecords *) { return 0; }
namespace openrac::renderer { unsigned readable(const RenderTarget &target) { return target.framebuffer; } }

struct Color { uint8_t r, g, b, a; };
// the game's CProg (prog/Draw__5CProg.cpp): the bar's scale, how much is left, the mode that picks the unfinished part's colour
struct Prog { int f0, max, total, remaining; uint8_t unknown[0x40]; int mode; Color back, early, middle, late; };

extern "C" {
void StartupDma__Fv(void);
void Draw__5CProg(Prog *);
}
void StartupGs(void);

int main(int, char **argv) {
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    openrac_guest_gs_reset();
    sly2_host_gs_connect();
    sly2_host_mmio_start();
    std::string error;
    sly2::host::DisplayWindowConfig config;
    config.hidden = true;
    config.vsync = false;
    config.picture_width = 512;  // the game's 512 x 224 field is the picture's width (the window's 640 x 448 shows it stretched)
    auto window = sly2::host::DisplayWindow::open(config, error);
    if (!window) { printf("no window: %s\n", error.c_str()); return 3; }
    window->connect();
    sly2::host::DisplayDriver driver;  // the GS's vertical blank, which StartupGs waits for once (SyncVBlank)
    driver.start();
    sly2_host_set_stack_registrar(sly2_host_dma_register_region);  // the game's chains name locals
    sly2_host_adopt_main_thread(SLY2_HOST_DEFAULT_MAIN_PRIORITY);
    StartupDma__Fv();
    StartupGs();

    Prog prog;
    memset(&prog, 0, sizeof prog);
    prog.max = 100;
    prog.total = 100;
    prog.remaining = 40;
    prog.mode = 1;
    prog.back = {255, 0, 0, 255};     // alpha 255: opaque (a lower alpha blends)
    prog.early = {0, 255, 0, 255};
    prog.middle = {0, 0, 255, 255};
    prog.late = {255, 255, 0, 255};
    Draw__5CProg(&prog);
    driver.stop();
    sly2_host_mmio_stop();

    std::vector<uint8_t> frame;
    int width = 0, height = 0;
    bool read = false;
    window->present([&] { read = window->read_frame(frame, width, height); });
    if (!read) { printf("no frame\n"); return 4; }
    FILE *out = fopen(argv[1], "wb");
    fprintf(out, "%d %d\n", width, height);
    fwrite(frame.data(), 1, frame.size(), out);
    fclose(out);
    printf("draws %zu vertices %zu\n", window->last_draws(), window->last_vertices());
    return 0;
}
"""


def f32(value):
    """A number as the console's single precision float holds it."""
    return struct.unpack("f", struct.pack("f", value))[0]


def game_rectangle(x0, y0, x1, y1):
    """FillScreenRect's rectangle in picture pixels: its 12.4 vertices in the 512 x 224 field, then the field onto the 640 x 448 picture."""
    def vertex(x, y):
        fixed_x = int(f32(f32(f32(x * f32(0.8)) + f32(1792.0)) * f32(16.0)))
        fixed_y = int(f32(f32(f32(y * f32(0.45454547)) + f32(1936.0)) * f32(16.0)))
        return (fixed_x - 1792 * 16) / 16.0 * 1.25, (fixed_y - 1936 * 16) / 16.0 * 2.0
    return vertex(x0, y0) + vertex(x1, y1)


def expected_rectangles(total, maximum, remaining, colours):
    """CProg::Draw's two rectangles from its own arithmetic, as (x0, y0, x1, y1, colour)."""
    full_width = int(f32(f32(f32(total) * f32(620.0)) / f32(maximum)))
    width = int(f32(f32(full_width) * f32(f32(total - remaining) / f32(total))))
    top = f32(float(int(412.90909)) * f32(1.1))
    bottom = f32(top + f32(6.6000004))
    return [(*game_rectangle(10.0, top, float(width + 10), bottom), colours[0]),
            (*game_rectangle(float(width + 10), top, float(full_width + 10), bottom), colours[1])]


@unittest.skipUnless(build_tools.available(), "needs a sly2-decomp checkout, clang and SDL3 (pkg-config)")
class FirstDrawingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = build_tools.make_build_directory()
        cls.binary = build_tools.build_program(PROGRAM, cls.build, "first_drawing", units=UNITS, tables=build_tools.GS_STARTUP_TABLES,
                                               host_modules=build_tools.GS_STARTUP_MODULES, stubs=True,
                                               defined_by_program=build_tools.HEAP_DEFINES, aliases=ALIASES)
        cls.frame_file = cls.build / "frame"
        cls.result = subprocess.run([str(cls.binary), str(cls.frame_file)], capture_output=True, text=True, timeout=120)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def test_the_progress_bar_the_game_draws_matches_its_own_formulas(self):
        if self.result.returncode == 3:
            self.skipTest(self.result.stdout.strip())  # no window or GL context can be opened here
        self.assertEqual(self.result.returncode, 0, self.result.stdout + self.result.stderr[-800:])
        width, height, frame = fc.read_frame_file(self.frame_file)
        reference = fc.Reference(width, height)
        red, green = (255, 0, 0), (0, 255, 0)
        # mode 1 picks the middle colour (blue) for the part not yet done; the part done is the back colour (red)
        blue = (0, 0, 255)
        for x0, y0, x1, y1, colour in expected_rectangles(100, 100, 40, [red, blue]):
            reference.draw(fc.Primitive("sprite", [fc.Vertex(x0, y0, colour), fc.Vertex(x1, y1, colour)]))
        comparison = fc.compare(reference, frame)
        message = comparison.describe()
        artifacts = os.environ.get("SLY2_FRAME_ARTIFACTS")
        if not comparison.ok and artifacts:
            message += "\n" + "\n".join(fc.write_artifacts(artifacts, "progress_bar", reference, frame, comparison))
        self.assertTrue(comparison.ok, message)
        self.assertGreater(comparison.compared, width * height // 2)
        self.assertNotIn(green, [tuple(frame[index:index + 3]) for index in range(0, len(frame), 4 * 997)])


class FormulaTest(unittest.TestCase):
    def test_the_rectangles_follow_the_game_arithmetic(self):
        (x0, y0, x1, y1, _), (x2, _, x3, _, _) = expected_rectangles(100, 100, 40, [(1, 1, 1), (2, 2, 2)])
        for found, wanted in zip((x0, x1, x2, x3), (10.0, 382.0, 382.0, 630.0)):
            self.assertAlmostEqual(found, wanted, delta=0.1)  # a 12.4 vertex truncates to a sixteenth of a field pixel (0.08 of a picture pixel)
        self.assertAlmostEqual(y0, 412.0, delta=0.125 * 2)  # 453.2 lines onto the 224 line field: the 12.4 vertex is a sixteenth short
        self.assertAlmostEqual(y1 - y0, 6.0, delta=0.25)


if __name__ == "__main__":
    unittest.main()

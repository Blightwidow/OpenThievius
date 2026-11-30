# SPDX-License-Identifier: AGPL-3.0-or-later
"""A GIF packet from the game's own DMA chain, through the host GIF channel, onto a window through the port's direct renderer.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. The game's DMAS builds the chain (a cnt run
carrying the packet, then an end), its func_00241728 starts it, the device walks it, and port/runtime/gs_stream.cpp decodes the
packet into draws that the direct renderer draws into a hidden window's frame, read back with glReadPixels.
"""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sly2_window_build as build_tools  # noqa: E402

PROGRAM = build_tools.PROGRAM_PRELUDE + r"""
alignas(16) static uint64_t g_buffer[128];
alignas(16) static unsigned char g_dmas[0x100];
int main(int, char **argv) {
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    sly2_host_dma_register_region(g_buffer, sizeof g_buffer);
    openrac_guest_gs_reset();
    sly2_host_gs_connect();
    sly2_host_mmio_start();

    std::string error;
    sly2::host::DisplayWindowConfig config;
    const bool show = std::getenv("SLY2_SHOW") != nullptr;  // run with SLY2_SHOW=1 to see the picture for a few seconds
    config.hidden = !show;
    config.vsync = show;
    config.repeat_last_frame = show;
    auto window = sly2::host::DisplayWindow::open(config, error);
    if (!window) { printf("no window: %s\n", error.c_str()); return 3; }
    window->connect();
    if (show) window->raise();

    std::vector<uint64_t> packet;
    const char *scenario = argv[1];
    const uint64_t origin = 2048 * 16;
    auto environment = std::vector<std::pair<uint64_t, uint64_t>>{
        {origin | (origin << 32), 0x18}, {10ull << 16, 0x4C}, {639ull << 16 | (447ull << 48), 0x40}, {0x30000ull, 0x47}};
    auto add = [&](std::initializer_list<std::pair<uint64_t, uint64_t>> more) { for (auto &w : more) environment.push_back(w); };
    if (!strcmp(scenario, "triangle")) {
        add({{3, 0x00}, {0x8000FF40u, 0x01}, {Xyz(origin - 1600, origin - 1600), 0x05}, {Xyz(origin + 1600, origin - 1600), 0x05}, {Xyz(origin - 1600, origin + 1600), 0x05}});
    } else if (!strcmp(scenario, "nothing")) {
        add({{6, 0x00}});
    }
    Packet(packet, environment);
    new (g_dmas) DMAS;  // the compiler-made constructor (retail's __4DMAS)
    AllocStatic__4DMASiP2QW(g_dmas, 64, g_buffer);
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

    // a point well inside the primitive: the triangle's right angle is at the top left of the picture's middle, so the centre is on its
    // far edge
    uint8_t inside[4] = {0}, corner[4] = {0};
    bool read = false;
    std::vector<uint8_t> frame_rgba;
    int frame_width = 0, frame_height = 0;
    size_t drawn = window->present([&] {
        const int width = window->drawable_width(), height = window->drawable_height();
        read = window->read_pixel(width * 17 / 40, height * 2 / 5, inside) &&
               window->read_pixel(3, 3, corner);
        if (const char *path = std::getenv("SLY2_FRAME_OUT")) {  // the frame as drawn, for a picture of it
            if (window->read_frame(frame_rgba, frame_width, frame_height)) {
                FILE *file = fopen(path, "wb");
                fprintf(file, "%d %d\n", frame_width, frame_height);
                fwrite(frame_rgba.data(), 1, frame_rgba.size(), file);
                fclose(file);
            }
        }
    });
    printf("drawn %zu read %d\n", drawn, read);
    printf("draws %zu vertices %zu\n", window->last_draws(), window->last_vertices());
    printf("inside %u %u %u\n", inside[0], inside[1], inside[2]);
    printf("corner %u %u %u\n", corner[0], corner[1], corner[2]);
    if (show) {
        // the same packet again each frame, for the eye
        for (int frame = 0; frame < 300; frame++) {
            window->present();
            std::this_thread::sleep_for(std::chrono::milliseconds(16));
        }
    }
    return 0;
}
"""


@unittest.skipUnless(build_tools.available(), "needs a sly2-decomp checkout, clang and SDL3 (pkg-config)")
class DisplayWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = build_tools.make_build_directory()
        cls.binary = build_tools.build_program(PROGRAM, cls.build, "game_direct")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.binary), name], capture_output=True, text=True, timeout=60)
        if done.returncode == 3:
            self.skipTest(done.stdout.strip())  # no window or GL context can be opened here (a session with no display)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_a_triangle_the_game_sent_is_drawn_in_the_colour_it_set_over_a_black_frame(self):
        lines = self.run_scenario("triangle")
        self.assertEqual(lines[:2], ["drawn 160 read 1", "draws 1 vertices 3"])
        self.assertEqual(lines[2], "inside 64 255 0")  # the packet's RGBAQ 0x8000FF40: red 0x40, green 0xFF, blue 0
        self.assertEqual(lines[3], "corner 0 0 0")

    def test_with_no_primitive_the_frame_stays_black(self):
        lines = self.run_scenario("nothing")
        self.assertEqual(lines[1:], ["draws 0 vertices 0", "inside 0 0 0", "corner 0 0 0"])


if __name__ == "__main__":
    unittest.main()

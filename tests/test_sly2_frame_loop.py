# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pieces of the game's frame loop that run on a host, driving a window: the game's own DMAS builds each frame's chain and its
SwapGsBuffers waits for the vertical blank, while the driver, the device, the GIF bridge and the direct renderer show the frames.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp), clang and SDL3. The frame loop runs on a guest thread of the
host kernel model and the window belongs to the main thread, which pumps the driver. A triangle moves across the picture, one step
per frame; run with SLY2_SHOW=1 to watch it in a visible window for a few seconds, SLY2_FRAME_OUT=<prefix> to write the last frame.
"""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sly2_window_build as build_tools  # noqa: E402

PROGRAM = build_tools.GS_DATA_ALIASES + r"""
#include <new>
#include "dmas.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <string>
#include <thread>
#include <vector>
#include "dma_address.h"
#include "display_driver.h"
#include "display_window.h"
#include "gs_bridge.h"
#include "heap.h"
#include "kernel.h"
#include "mmio.h"
#include "renderer/renderer.h"
#include "openrac/native_gs.h"

// the Sly 1 hooks of the texture pool and the multisample adapter of sdl_renderer.cpp: stand-ins that say there is nothing
extern "C" void sly1_native_trace_texture_lookup(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) {}
struct NativeSlyTextureRecords;
extern "C" int sly1_native_get_texture_records(uint32_t, uint32_t, uint32_t, NativeSlyTextureRecords *) { return 0; }
namespace openrac::renderer { unsigned readable(const RenderTarget &target) { return target.framebuffer; } }


extern "C" {
void func_001AE168(void);          // the game's heap start-up
void StartupDma__Fv(void);
void InitStackImpl__Fv(void);
void FreeStackImpl__Fv(void);
void AllocStack__4DMASi(void *, int);
void *sceDmaGetChan(unsigned index);
void AddDmaCnt__4DMAS(void *);
void AddDmaBulk__4DMASiP2QW(void *, int, void *);
void AddDmaEnd__4DMAS(void *);
void Detach__4DMASPiPP2QW(void *, unsigned *, void **);
void func_00241728(void *channel, void *tag);
}
void StartupGs(void);
void SwapGsBuffers(void);

alignas(16) static unsigned char g_dmas[0x100];
static const int kFrames = 40;
static std::atomic<int> g_frames_built{0};
static std::atomic<bool> g_guest_done{false};

static void Packet(std::vector<uint64_t> &out, std::vector<std::pair<uint64_t, uint64_t>> writes) {
    out.push_back(writes.size() | (1ull << 15) | (1ull << 60));
    out.push_back(0xE);
    for (auto &write : writes) { out.push_back(write.first); out.push_back(write.second); }
}
static uint64_t Xyz(int x, int y) { return uint64_t(x) | (uint64_t(y) << 16) | (uint64_t(0x800000) << 32); }

// the guest thread: what the game's frame loop does each frame, with the moving triangle in place of its draw lists
static void Guest() {
    sly2_host_adopt_main_thread(SLY2_HOST_DEFAULT_MAIN_PRIORITY);
    StartupDma__Fv();  // the game's own start-up steps, in the order of its table (D_002BFCE0): the DMA channels, then the graphics,
    StartupGs();       // which lays out the display and draw environments, builds the clear packets and waits for a vertical blank,
    func_001AE168();   // then the heap the game's allocator hands out, one block registered with the DMA
    volatile uint32_t *gif = static_cast<volatile uint32_t *>(sceDmaGetChan(2));
    const uint64_t origin = 2048 * 16;
    for (int frame = 0; frame < kFrames; frame++) {
        const int left = origin - 1600 + frame * 16 * 4;  // four pixels a frame
        std::vector<uint64_t> packet;
        Packet(packet, {{origin | (origin << 32), 0x18}, {10ull << 16, 0x4C}, {639ull << 16 | (447ull << 48), 0x40}, {0x30000ull, 0x47},
                        {3, 0x00}, {0x8000FF40u, 0x01}, {Xyz(left, origin - 800), 0x05}, {Xyz(left + 3200, origin - 800), 0x05},
                        {Xyz(left, origin + 800), 0x05}});
        InitStackImpl__Fv();           // the frame's stack of the game's heap
        new (g_dmas) DMAS;  // the compiler-made constructor (retail's __4DMAS)
        AllocStack__4DMASi(g_dmas, 64);   // the chain's buffer comes from the game's own stack allocator
        AddDmaCnt__4DMAS(g_dmas);
        AddDmaBulk__4DMASiP2QW(g_dmas, int(packet.size() / 2), packet.data());
        AddDmaEnd__4DMAS(g_dmas);
        unsigned count = 0;
        void *first = nullptr;
        Detach__4DMASPiPP2QW(g_dmas, &count, &first);
        func_00241728(const_cast<uint32_t *>(gif), first);
        SwapGsBuffers();   // waits for the vertical blank, swaps the display environments, waits for the GIF path
        FreeStackImpl__Fv();
        g_frames_built = frame + 1;
    }
    g_guest_done = true;
}

int main(int, char **argv) {
    const bool show = std::getenv("SLY2_SHOW") != nullptr;
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    sly2_host_set_stack_registrar(sly2_host_dma_register_region);  // the game's chains name locals (ClearFrameBuffers)
    openrac_guest_gs_reset();
    sly2_host_gs_connect();
    std::string error;
    sly2::host::DisplayWindowConfig config;
    config.hidden = !show;
    config.vsync = false;
    auto window = sly2::host::DisplayWindow::open(config, error);
    if (!window) { printf("no window: %s\n", error.c_str()); return 3; }
    window->connect();
    if (show) window->raise();
    sly2_host_mmio_start();

    // the frames the driver shows: the leftmost lit column of the row through the triangle's middle, in the picture's pixels
    std::vector<int> columns;
    std::vector<uint8_t> frame_rgba;
    int frame_width = 0, frame_height = 0;
    sly2::host::DisplayDriver driver([&](const std::function<void()> &after_draw) {
        window->present([&] {
            if (after_draw) after_draw();
            const int width = window->drawable_width(), height = window->drawable_height();
            const int row = height / 2;
            int found = -1;
            for (int x = 0; x < width && found < 0; x++) {
                uint8_t pixel[4];
                if (window->read_pixel(x, row, pixel) && pixel[1] > 200) found = x * 640 / width;
            }
            columns.push_back(found);
            if (std::getenv("SLY2_FRAME_OUT")) window->read_frame(frame_rgba, frame_width, frame_height);
        });
    }, 60.0);
    driver.start();
    std::thread guest(Guest);
    while (!g_guest_done.load()) driver.pump(std::chrono::milliseconds(20));
    for (int more = 0; more < 4; more++) driver.pump(std::chrono::milliseconds(30));
    guest.join();
    driver.stop();
    sly2_host_mmio_stop();

    // the lit frames in the order they were shown: the triangle only ever moves right
    int lit = 0, previous = -1;
    bool monotonic = true;
    for (int column : columns) {
        if (column < 0) continue;
        lit++;
        if (column < previous) monotonic = false;
        previous = column;
    }
    printf("frames built %d, vblanks at least that many %d\n", g_frames_built.load(), driver.vblanks() >= uint64_t(kFrames));
    printf("shown %d, lit at least 10 %d, never moves left %d\n", int(driver.presented() >= 10), lit >= 10, monotonic);
    if (std::getenv("SLY2_TRACE_COLUMNS")) { for (int c : columns) printf("%d ", c); printf("\n"); }
    int first = -1, last = -1;
    for (int c : columns) if (c >= 0) { if (first < 0) first = c; last = c; }
    printf("first column %d last column %d\n", first, last);
    if (const char *path = std::getenv("SLY2_FRAME_OUT")) {
        FILE *file = fopen(path, "wb");
        fprintf(file, "%d %d\n", frame_width, frame_height);
        fwrite(frame_rgba.data(), 1, frame_rgba.size(), file);
        fclose(file);
    }
    return 0;
}
"""


@unittest.skipUnless(build_tools.available(), "needs a sly2-decomp checkout, clang and SDL3 (pkg-config)")
class FrameLoopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = build_tools.make_build_directory()
        cls.binary = build_tools.build_program(
            PROGRAM, cls.build, "frame_loop", units=build_tools.GS_STARTUP_UNITS + ["memcard-memory/memcard_memory_1ae150.cpp"],
            tables=build_tools.GS_STARTUP_TABLES, host_modules=build_tools.GS_STARTUP_MODULES, stubs=True,
            defined_by_program=build_tools.HEAP_DEFINES)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_program(self):
        done = subprocess.run([str(self.binary), "run"], capture_output=True, text=True, timeout=120)
        if done.returncode == 3:
            self.skipTest(done.stdout.strip())
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        return done.stdout.splitlines()

    def test_the_games_swap_and_chains_drive_a_window_frame_by_frame(self):
        lines = self.run_program()
        self.assertEqual(lines[0], "frames built 40, vblanks at least that many 1")
        self.assertEqual(lines[1], "shown 1, lit at least 10 1, never moves left 1")
        first, last = [int(value) for value in lines[-1].split()[2::3]]
        self.assertGreater(last - first, 100)  # 40 frames of four pixels, some of them shown late or together


if __name__ == "__main__":
    unittest.main()

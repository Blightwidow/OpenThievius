# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pieces of the game's frame loop that run on a host, driving a window: the game's own DMAS builds each frame's chain and its
SwapGsBuffers waits for the vertical blank, while the driver, the device, the GIF bridge and the direct renderer show the frames.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp), clang and SDL3. The frame loop runs on a guest thread of the
host kernel model and the window belongs to the main thread, which pumps the driver. A triangle moves across the picture, one step
per frame; run with SLY2_SHOW=1 to watch it in a visible window for a few seconds, SLY2_FRAME_OUT=<prefix> to write the last frame.
"""

import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
RUNTIME = ROOT / "port" / "runtime"
sys.path.insert(0, str(ROOT / "port" / "tools"))

import link_report  # noqa: E402
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

UNITS = ["dmas/StartupDma_file.cpp", "sdk/sceDmaGetChan.cpp", "sdk/fun_00241728.cpp", "sdk/fun_002413e0.cpp", "sdk/fun_00241368.c",
         "sdk/fun_00241830.c", "gs/BlendDisplayOnBufferMismatch_file.cpp", "sdk/sceGsPutDispEnv.cpp", "sdk/sceGsPutDrawEnv.cpp",
         "sdk/sceGsSetHalfOffset.c", "sdk/sceGsSwapDBuff.cpp", "rwm/NewSema_file.cpp", "sdk/fun_002405f0.c",
         "memcard-memory/memcard_memory_1ae150.cpp"]
PROGRAM_DEFINES = set()  # what the program itself defines
HEAP_DEFINES = {"g_2f6380", "g_2f6384", "g_2f6388", "B_002F638C", "g_2f639c", "B_002F6390", "B_002F63A0"}  # port/sly2/host/heap.cpp
TABLES = ("DMACHANNEL *D_002C6710[", "unsigned int D_002C66F0[8]")  # the DMA channels' register blocks and the GS mode, as staged

PROGRAM = r"""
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
void InitStackImpl__Fv(void);
void FreeStackImpl__Fv(void);
void AllocStack__4DMASi(void *, int);
extern char B_002DEB80[], B_002DFB4C[], B_002DFB40[], g_2dedb0[];
int NewSema(int initial, int maximum);
void *sceDmaGetChan(unsigned index);
void AddDmaCnt__4DMAS(void *);
void AddDmaBulk__4DMASiP2QW(void *, int, void *);
void AddDmaEnd__4DMAS(void *);
void Detach__4DMASPiPP2QW(void *, unsigned *, void **);
void func_00241728(void *channel, void *tag);
}
int VBlankS_Interrupt(int);
void SwapGsBuffers(void);
struct CRITSECT;
void InitCritSect(CRITSECT *);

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
    func_001AE168();   // the heap the game's allocator hands out, one block registered with the DMA
    *(uint64_t *)(B_002DEB80 + 0x10) = 0x0ull;           // the display environments' DISPFB, a page apart as sceGsSetDefDBuff makes them
    *(uint64_t *)(B_002DEB80 + 0x28 + 0x10) = 0x70ull;
    InitCritSect((CRITSECT *)B_002DFB40);
    *(int *)B_002DFB4C = NewSema(0, 1);
    AddIntcHandler(2, VBlankS_Interrupt, 0);
    EnableIntc(2);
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

RENDERER_SOURCES = [
    "renderer/direct.cpp", "renderer/gl.cpp", "renderer/texture.cpp", "renderer/texture_pack.cpp", "renderer/texture_pool.cpp",
    "renderer/shader.cpp", "renderer/gl_warmup.cpp", "renderer/program_cache.cpp", "renderer/render_opt.cpp", "renderer/framebuffer.cpp",
    "common/env.cpp", "common/log.cpp", "common/stats.cpp", "common/parallel.cpp", "common/json.cpp", "common/breadcrumbs.cpp",
    "common/cache_folder.cpp", "common/crash.cpp", "common/crash_symbols.cpp", "common/process.cpp", "common/system_info.cpp",
    "common/profiler.cpp", "common/perf_capture.cpp", "common/precise_wait.cpp", "common/sampler.cpp", "common/slow_cpu.cpp",
    "common/zip_writer.cpp", "common/ps2_float.cpp", "sly1/build_info.cpp", "platform/window.cpp", "platform/gpu_driver.cpp",
]



def sdl3_flags():
    """(compile flags, link flags) of SDL3 from pkg-config, or None."""
    if not shutil.which("pkg-config"):
        return None
    compile_flags = subprocess.run(["pkg-config", "--cflags", "sdl3"], capture_output=True, text=True)
    link_flags = subprocess.run(["pkg-config", "--libs", "sdl3"], capture_output=True, text=True)
    if compile_flags.returncode or link_flags.returncode:
        return None
    return compile_flags.stdout.split(), link_flags.stdout.split()



def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


def staged_table_line(staged, prefix):
    for path in sorted((staged / "src" / "data").glob("*.cpp")):
        for line in path.read_text().splitlines():
            if line.startswith(prefix):
                return line
    return None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang") and sdl3_flags(),
                     "needs a sly2-decomp checkout, clang and SDL3 (pkg-config)")
class FrameLoopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST),
                                             sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        staged = Path(stage_sly2.stage(source, cls.build / "stage", classified)["staged_root"])
        mini = cls.build / "mini"
        (mini / "src" / "data").mkdir(parents=True)
        os.symlink(staged / "include", mini / "include")
        lines = [staged_table_line(staged, prefix) for prefix in TABLES]
        assert all(lines), "the staged data does not hold the tables the frame loop needs"
        (mini / "src" / "data" / "tables.cpp").write_text('#include "types.h"\n#include "dmachannel.h"\n#include "sly2_host_mmio.h"\n' + "\n".join(lines) + "\n")
        for unit in UNITS:
            (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(staged / "src" / unit, mini / "src" / unit)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        result = link_report.analyse(empty, mini, cls.build / "objects", set())
        assert not result["failed"], result["failed"]
        link_report.write_aliases(str(cls.build / "aliases.c"), result)
        result["missing"] = [row for row in result["missing"]
                             if not row["symbol"].startswith("sly2_host_") and row["symbol"] not in PROGRAM_DEFINES | HEAP_DEFINES]
        link_report.write_stubs(str(cls.build / "stubs.c"), result, placeholders=True)
        shaders = cls.build / "shaders"
        shaders.mkdir()
        done = subprocess.run([sys.executable, str(ROOT / "port" / "tools" / "embed_renderer_shaders.py"), "--out", str(shaders),
                               *(str(ROOT / "port" / "renderer" / "shaders" / name)
                                 for name in ("direct.vert", "direct.frag", "upscaled_texture_colours.glsl"))],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        (cls.build / "program.cpp").write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(HOST), "-I", str(HOST / "include"), "-I", str(RUNTIME / "include"),
                   "-I", str(ROOT / "port" / "common"), "-I", str(ROOT / "port"), "-I", str(shaders), *sdl3_flags()[0]]
        jobs = [["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
                ["clang", "-c", "-w", "-x", "c", str(cls.build / "stubs.c"), "-o", str(cls.build / "stubs.o")],
                ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")],
                ["clang++", "-std=c++20", "-w", "-c", *include, str(shaders / "renderer_shaders.cpp"), "-o", str(cls.build / "shaders.o")]]
        names = ["aliases.o", "stubs.o", "program.o", "shaders.o"]
        for name, path in (("heap", HOST), ("dmas_virtual", HOST), ("mmio", HOST), ("kernel", HOST), ("dma_address", HOST), ("trap", HOST), ("gs_bridge", HOST), ("gs_services", HOST),
                           ("display_window", HOST), ("display_driver", HOST), ("macos_app", HOST), ("gs_stream", RUNTIME)):
            jobs.append(["clang++", "-std=c++20", "-w", "-c", *include, str(path / (name + ".cpp")), "-o", str(cls.build / (name + ".o"))])
            names.append(name + ".o")
        for source_file in RENDERER_SOURCES:
            out = source_file.replace("/", "_") + ".o"
            jobs.append(["clang++", "-std=c++20", "-w", "-O1", "-c", *include, str(ROOT / "port" / source_file), "-o", str(cls.build / out)])
            names.append(out)
        with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
            for done in pool.map(lambda job: subprocess.run(job, capture_output=True, text=True), jobs):
                assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in (cls.build / "objects").rglob("*.o"))
        done = subprocess.run(["clang++", *objects, *(str(cls.build / name) for name in names), *sdl3_flags()[1], "-o", str(cls.build / "frame_loop")],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_program(self):
        done = subprocess.run([str(self.build / "frame_loop"), "run"], capture_output=True, text=True, timeout=120)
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

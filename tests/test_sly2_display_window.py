# SPDX-License-Identifier: AGPL-3.0-or-later
"""A GIF packet from the game's own DMA chain, through the host GIF channel, onto a window through the port's direct renderer.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. The game's DMAS builds the chain (a cnt run
carrying the packet, then an end), its func_00241728 starts it, the device walks it, and port/runtime/gs_stream.cpp decodes the
packet into draws that the direct renderer draws into a hidden window's frame, read back with glReadPixels.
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
         "sdk/fun_00241830.c"]

PROGRAM = r"""
#include <new>
#include "dmas.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <chrono>
#include <cstdlib>
#include <string>
#include <thread>
#include <vector>
#include "dma_address.h"
#include "gs_bridge.h"
#include "mmio.h"
#include "openrac/native_gs.h"
#include "display_window.h"
#include "renderer/renderer.h"

extern "C" {
char D_002CE488[64];
int g_2de59c, g_2de598, g_2de594, g_2de5a0, B_002DE590;
void func_00236960(const char *) {}
void *PvAllocCopyImpl(void *, int, void *, int) { return nullptr; }
void *CreateSlotheapSwAlign(void *, int, int, int) { return nullptr; }
char g_2dd590[64];
int B_002DD2E0, B_002DD2E4, B_002DD2E8, B_002DD2EC, B_002DD2F0, B_002DD2F4;
int B_004520A8, B_004520D0, B_004520F8, B_00452120, B_00452148, B_00452170;
void CopyAqw__FPvT0i_157660(void *destination, void *source, int quadwords) { memcpy(destination, source, quadwords * 16); }
int sceDmaReset(int) { return 0; }
int sceGsResetPath() { return 0; }
void *sceDmaGetChan(unsigned index);
}
void *PvAllocStackImpl__Fi(void *, int) { return nullptr; }
extern "C" {
void AllocStatic__4DMASiP2QW(void *, int, void *);
void AddDmaCnt__4DMAS(void *);
void AddDmaBulk__4DMASiP2QW(void *, int, void *);
void AddDmaEnd__4DMAS(void *);
void Detach__4DMASPiPP2QW(void *, unsigned *, void **);
void func_00241728(void *channel, void *tag);
}

alignas(16) static uint64_t g_buffer[128];
alignas(16) static unsigned char g_dmas[0x100];
// the Sly 1 hooks the texture pool offers (live image records) and the adapter sdl_renderer.cpp gives for a multisampled target:
// stand-ins that say there is nothing
extern "C" void sly1_native_trace_texture_lookup(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) {}
struct NativeSlyTextureRecords;
extern "C" int sly1_native_get_texture_records(uint32_t, uint32_t, uint32_t, NativeSlyTextureRecords *) { return 0; }
namespace openrac::renderer { unsigned readable(const RenderTarget &target) { return target.framebuffer; } }
// a GIF packet in the packed A+D format: a tag, then one data and one register address per quadword
static void Packet(std::vector<uint64_t> &out, std::vector<std::pair<uint64_t, uint64_t>> writes) {
    out.push_back(writes.size() | (1ull << 15) | (1ull << 60));  // NLOOP, EOP, FLG 0 (packed), NREG 1
    out.push_back(0xE);                                           // register A+D
    for (auto &write : writes) { out.push_back(write.first); out.push_back(write.second); }
}

// z is the depth the chip keeps (24 bits, bigger is nearer)
static uint64_t Xyz(int x, int y, uint32_t z = 0x800000) { return uint64_t(x) | (uint64_t(y) << 16) | (uint64_t(z) << 32); }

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


def channel_table_unit(staged):
    for path in sorted((staged / "src" / "data").glob("*.cpp")):
        lines = [line for line in path.read_text().splitlines() if line.startswith("DMACHANNEL *D_002C6710[")]
        if lines:
            return '#include "types.h"\n#include "dmachannel.h"\n#include "sly2_host_mmio.h"\n' + "\n".join(lines) + "\n"
    return None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang") and sdl3_flags(),
                     "needs a sly2-decomp checkout, clang and SDL3 (pkg-config)")
class DisplayWindowTest(unittest.TestCase):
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
        (mini / "src" / "data" / "dma_channels.cpp").write_text(channel_table_unit(staged))
        for unit in UNITS:
            (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(staged / "src" / unit, mini / "src" / unit)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        result = link_report.analyse(empty, mini, cls.build / "objects", set())
        assert not result["failed"], result["failed"]
        link_report.write_aliases(str(cls.build / "aliases.c"), result)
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
                ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")],
                ["clang++", "-std=c++20", "-w", "-c", *include, str(shaders / "renderer_shaders.cpp"), "-o", str(cls.build / "shaders.o")]]
        names = ["aliases.o", "program.o", "shaders.o"]
        for name, path in (("mmio", HOST), ("dmas_virtual", HOST), ("kernel", HOST), ("dma_address", HOST), ("trap", HOST), ("gs_bridge", HOST), ("display_window", HOST), ("macos_app", HOST), ("gs_stream", RUNTIME)):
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
        done = subprocess.run(["clang++", *objects, *(str(cls.build / name) for name in names), *sdl3_flags()[1], "-o", str(cls.build / "game_direct")],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.build / "game_direct"), name], capture_output=True, text=True, timeout=60)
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

# SPDX-License-Identifier: AGPL-3.0-or-later
"""A GIF packet from the game's own DMA chain, through the host GIF channel, into the port's direct renderer (its GIF interpreter).

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. The game's DMAS builds the chain (a cnt run
carrying the packet, then an end), its _SendDmaChain starts it, the device walks it, and port/runtime/gs_stream.cpp decodes the
packet into draw vertices (the interpreter makes no GL calls, so this runs without a window).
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

UNITS = ["dmas/StartupDma_file.cpp", "sdk/sceDmaGetChan.cpp", "sdk/_SendDmaChain.cpp", "sdk/fun_002413e0.cpp", "sdk/fun_00241368.c",
         "sdk/StopDmaChannel.c"]

PROGRAM = r"""
#include <new>
#include "dmas.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <chrono>
#include <thread>
#include <vector>
#include "dma_address.h"
#include "gs_bridge.h"
#include "mmio.h"
#include "openrac/native_gs.h"
#include "direct_display.h"
#include "renderer/renderer.h"

extern "C" {
char D_002CE488[64];
int g_2de59c, g_2de598, g_2de594, g_2de5a0, g_pdmachanVif0;
void func_00236960(const char *) {}
void *PvAllocCopyImpl(void *, int, void *, int) { return nullptr; }
void *CreateSlotheapSwAlign(void *, int, int, int) { return nullptr; }
char g_2dd590[64];
int g_cinitSlotheapPair, g_cinitSlotheapVarb, g_cinitSlotheapFrame, g_cinitSlotheapProc, g_cinitSlotheapSidebag, g_cinitSlotheapMethod;
int g_slotheapPair, g_slotheapVarb, g_slotheapFrame, g_slotheapProc, g_slotheapSidebag, g_slotheapMethod;
void CopyQuadwords_157660(void *destination, void *source, int quadwords) { memcpy(destination, source, quadwords * 16); }
int sceDmaReset(int) { return 0; }
int sceGsResetPath() { return 0; }
void *sceDmaGetChan(unsigned index);
}
void *AllocateBackMemory(void *, int) { return nullptr; }
extern "C" {
void AllocStatic__4DMASiP2QW(void *, int, void *);
void AddDmaCnt__4DMAS(void *);
void AppendPacketQuadwords(void *, int, void *);
void AddDmaEndTag(void *);
void DetachPacketBuffer(void *, unsigned *, void **);
void _SendDmaChain(void *channel, void *tag);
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

static uint64_t Xyz(int x, int y) { return uint64_t(x) | (uint64_t(y) << 16); }

int main(int, char **argv) {
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    sly2_host_dma_register_region(g_buffer, sizeof g_buffer);
    openrac_guest_gs_reset();
    sly2_host_gs_connect();
    sly2::host::DirectDisplay display;
    display.connect();
    sly2_host_mmio_start();

    std::vector<uint64_t> packet;
    const char *scenario = argv[1];
    if (!strcmp(scenario, "triangle")) {
        // the drawing environment the game sets before a primitive: offset, frame (640 wide), scissor, test
        const uint64_t origin = 2048 * 16;
        Packet(packet, {{origin | (origin << 32), 0x18}, {10ull << 16, 0x4C}, {639ull << 16 | (447ull << 48), 0x40}, {0x30000, 0x47},
                        {3, 0x00}, {0x00FF8040, 0x01}, {Xyz(origin + 160, origin + 320), 0x05}, {Xyz(origin + 480, origin + 320), 0x05},
                        {Xyz(origin + 160, origin + 640), 0x05}});
    } else if (!strcmp(scenario, "sprite")) {
        const uint64_t origin = 2048 * 16;
        Packet(packet, {{origin | (origin << 32), 0x18}, {10ull << 16, 0x4C}, {639ull << 16 | (447ull << 48), 0x40}, {0x30000, 0x47},
                        {6, 0x00}, {0xFF000010u, 0x01}, {Xyz(origin, origin), 0x05}, {Xyz(origin + 1600, origin + 800), 0x05}});
    }
    new (g_dmas) DMAS;  // the compiler-made constructor (retail's __4DMAS)
    AllocStatic__4DMASiP2QW(g_dmas, 64, g_buffer);
    AddDmaCnt__4DMAS(g_dmas);
    AppendPacketQuadwords(g_dmas, int(packet.size() / 2), packet.data());
    AddDmaEndTag(g_dmas);
    unsigned count = 0;
    void *first = nullptr;
    DetachPacketBuffer(g_dmas, &count, &first);
    volatile uint32_t *gif = static_cast<volatile uint32_t *>(sceDmaGetChan(2));
    _SendDmaChain(const_cast<uint32_t *>(gif), first);
    for (int attempt = 0; attempt < 2000 && (*gif & 0x100); attempt++) std::this_thread::sleep_for(std::chrono::milliseconds(1));
    sly2_host_mmio_stop();

    display.inspect([&](const openrac::renderer::GifInterpreter &interpreter) {
        printf("error '%s' vertices %zu draws %zu\n", interpreter.error().c_str(), interpreter.vertices().size(), interpreter.draws().size());
        for (auto &v : interpreter.vertices()) printf("%.4f %.4f %.4f rgba %02x%02x%02x%02x\n", v.x, v.y, v.z, v.rgba[0], v.rgba[1], v.rgba[2], v.rgba[3]);
    });
    return 0;
}
"""

RENDERER_SOURCES = [
    "renderer/direct.cpp", "renderer/gl.cpp", "renderer/texture.cpp", "renderer/texture_pack.cpp", "renderer/texture_pool.cpp",
    "renderer/shader.cpp", "renderer/gl_warmup.cpp", "renderer/program_cache.cpp", "renderer/render_opt.cpp", "renderer/framebuffer.cpp",
    "common/env.cpp", "common/log.cpp", "common/stats.cpp", "common/parallel.cpp", "common/json.cpp", "common/breadcrumbs.cpp",
    "common/cache_folder.cpp", "common/crash.cpp", "common/crash_symbols.cpp", "common/process.cpp", "common/system_info.cpp",
    "common/profiler.cpp", "common/perf_capture.cpp", "common/precise_wait.cpp", "common/sampler.cpp", "common/slow_cpu.cpp",
    "common/zip_writer.cpp", "common/ps2_float.cpp", "sly1/build_info.cpp",
]


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


def channel_table_unit(staged):
    for path in sorted((staged / "src" / "data").glob("*.cpp")):
        lines = [line for line in path.read_text().splitlines() if line.startswith("DMACHANNEL *g_apdmachanRegisters[")]
        if lines:
            return '#include "types.h"\n#include "dmachannel.h"\n#include "sly2_host_mmio.h"\n' + "\n".join(lines) + "\n"
    return None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang"),
                     "needs a sly2-decomp checkout and clang")
class DirectRendererTest(unittest.TestCase):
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
                   "-I", str(ROOT / "port" / "common"), "-I", str(ROOT / "port"), "-I", str(shaders)]
        jobs = [["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
                ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")],
                ["clang++", "-std=c++20", "-w", "-c", *include, str(shaders / "renderer_shaders.cpp"), "-o", str(cls.build / "shaders.o")]]
        names = ["aliases.o", "program.o", "shaders.o"]
        for name, path in (("mmio", HOST), ("dmas_virtual", HOST), ("kernel", HOST), ("dma_address", HOST), ("vif1", HOST), ("vu1", HOST), ("trap", HOST), ("gs_bridge", HOST), ("direct_display", HOST), ("gs_stream", RUNTIME)):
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
        done = subprocess.run(["clang++", *objects, *(str(cls.build / name) for name in names), "-o", str(cls.build / "game_direct")],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.build / "game_direct"), name], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_a_triangle_the_game_sent_becomes_one_draw_of_three_vertices(self):
        lines = self.run_scenario("triangle")
        self.assertEqual(lines[0], "error '' vertices 3 draws 1")
        self.assertEqual([line.split()[:2] for line in lines[1:]],
                         [["0.0391", "-0.0893"], ["0.1172", "-0.0893"], ["0.0391", "-0.1786"]])

    def test_the_vertices_carry_the_colour_the_packet_set(self):
        self.assertEqual({line.split()[4] for line in self.run_scenario("triangle")[1:]}, {"4080ff00"})

    def test_a_sprite_becomes_one_draw_of_two_triangles(self):
        lines = self.run_scenario("sprite")
        self.assertEqual(lines[0], "error '' vertices 6 draws 1")


if __name__ == "__main__":
    unittest.main()

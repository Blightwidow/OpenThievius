# SPDX-License-Identifier: AGPL-3.0-or-later
"""A GIF packet from the game's own DMA chain, through the host GIF channel, into the Sly 1 runtime's GIF parser.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. The game's DMAS builds the chain (a cnt run
carrying the packet, then an end), its _SendDmaChain starts it, the device walks it, and port/runtime/gs_stream.cpp decodes the
GS register writes in the packet into vertices.
"""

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
static std::vector<size_t> g_renderer_sizes;
static void Renderer(void *, const void *, size_t bytes, const char *origin) { if (!strcmp(origin, "sly2")) g_renderer_sizes.push_back(bytes); }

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
    sly2_host_gs_set_renderer(Renderer, nullptr);
    sly2_host_mmio_start();

    std::vector<uint64_t> packet;
    const char *scenario = argv[1];
    if (!strcmp(scenario, "triangle")) {
        Packet(packet, {{3, 0x00}, {0x00FF8040, 0x01}, {Xyz(160, 320), 0x05}, {Xyz(480, 320), 0x05}, {Xyz(160, 640), 0x05}});
    } else if (!strcmp(scenario, "sprite")) {
        Packet(packet, {{6, 0x00}, {0xFF000000u | 0x10, 0x01}, {Xyz(0, 0), 0x05}, {Xyz(1600, 800), 0x05}});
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

    openrac_guest_gs_publish_frame();  // the parser keeps the vertices of the frame being drawn until it is published
    openrac_gs_vertex vertices[16];
    size_t found = openrac_guest_gs_read_vertices(vertices, 16);
    printf("quadwords %llu, renderer saw", (unsigned long long)sly2_host_gs_quadwords());
    for (size_t size : g_renderer_sizes) printf(" %zu", size);
    printf(", vertices %zu\n", found);
    for (size_t index = 0; index < found; index++) printf("%.1f %.1f %08x\n", vertices[index].x, vertices[index].y, vertices[index].rgba);
    return 0;
}
"""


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
class GsBridgeTest(unittest.TestCase):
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
        (cls.build / "program.cpp").write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(HOST), "-I", str(HOST / "include"), "-I", str(RUNTIME / "include"),
                   "-I", str(ROOT / "port" / "common"), "-I", str(ROOT / "port")]
        steps = [["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
                 ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")]]
        for name, path in (("mmio", HOST), ("dmas_virtual", HOST), ("kernel", HOST), ("dma_address", HOST), ("vif1", HOST), ("vu1", HOST), ("trap", HOST), ("gs_bridge", HOST), ("gs_stream", RUNTIME)):
            steps.append(["clang++", "-std=c++20", "-w", "-c", *include, str(path / (name + ".cpp")), "-o", str(cls.build / (name + ".o"))])
        for step in steps:
            done = subprocess.run(step, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in (cls.build / "objects").rglob("*.o"))
        done = subprocess.run(["clang++", *objects, *(str(cls.build / name) for name in (
            "aliases.o", "program.o", "mmio.o", "dmas_virtual.o", "kernel.o", "dma_address.o", "vif1.o", "vu1.o", "trap.o", "gs_bridge.o", "gs_stream.o")),
            "-o", str(cls.build / "game_gs")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.build / "game_gs"), name], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_a_triangle_in_a_chain_the_game_built_reaches_the_parser_as_three_vertices(self):
        lines = self.run_scenario("triangle")
        self.assertEqual(lines[0], "quadwords 6, renderer saw 96, vertices 3")
        self.assertEqual([line.split()[:2] for line in lines[1:]], [["10.0", "20.0"], ["30.0", "20.0"], ["10.0", "40.0"]])

    def test_the_vertices_carry_the_colour_the_packet_set(self):
        colours = {line.split()[2] for line in self.run_scenario("triangle")[1:]}
        self.assertEqual(len(colours), 1)

    def test_a_sprite_becomes_two_triangles(self):
        lines = self.run_scenario("sprite")
        self.assertEqual(lines[0], "quadwords 5, renderer saw 80, vertices 6")
        self.assertEqual(lines[1].split()[:2], ["0.0", "0.0"])
        self.assertEqual(lines[3].split()[:2], ["100.0", "50.0"])


if __name__ == "__main__":
    unittest.main()

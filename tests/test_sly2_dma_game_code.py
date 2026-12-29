# SPDX-License-Identifier: AGPL-3.0-or-later
"""The game's own DMA buffer builder (DMAS), built from the staged decompilation, feeding the host GIF channel.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. The game builds a chain with its own
AddDmaCnt, AddDmaRefs, AddDmaCall and AddDmaEnd, starts it with its own _SendDmaChain, and the host's GIF channel walks the
tags the game wrote and hands the sink the quadwords they name: the pointers the game puts in a tag are the synthetic addresses
of port/sly2/host/dma_address.cpp.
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
sys.path.insert(0, str(ROOT / "port" / "tools"))

import link_report  # noqa: E402
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

UNITS = ["dmas/StartupDma_file.cpp", "sdk/sceDmaGetChan.cpp", "sdk/_SendDmaChain.cpp", "sdk/fun_002413e0.cpp", "sdk/fun_00241368.c", "sdk/StopDmaChannel.c"]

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
#include "mmio.h"

extern "C" {
// what the decompilation does not carry yet or another subsystem provides
char D_002CE488[64];
int g_2de59c, g_2de598, g_2de594, g_2de5a0, g_pdmachanVif0;
void func_00236960(const char *) {}
void *PvAllocCopyImpl(void *, int, void *, int) { return nullptr; }
void *CreateSlotheapSwAlign(void *, int, int, int) { return nullptr; }
char g_2dd590[64];
int g_cinitSlotheapPair, g_cinitSlotheapVarb, g_cinitSlotheapFrame, g_cinitSlotheapProc, g_cinitSlotheapSidebag, g_cinitSlotheapMethod;     // the slotheap statics of the same file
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
void AddDmaRefs__4DMASiP2QW(void *, int, void *);
void AddDmaCallTag(void *, void *);
void AddDmaRet__4DMAS(void *);
void AddDmaEndTag(void *);
void DetachPacketBuffer(void *, unsigned *, void **);
void _SendDmaChain(void *channel, void *tag);
}

static std::vector<std::vector<uint64_t>> g_runs;
static void Sink(void *, const void *data, uint32_t quadwords) {
    const uint64_t *words = static_cast<const uint64_t *>(data);
    g_runs.emplace_back(words, words + quadwords * 2);
}

alignas(16) static uint64_t g_buffer[128];   // the DMAS's buffer
alignas(16) static uint64_t g_data[8];       // data a ref names
alignas(16) static uint64_t g_subroutine[8]; // a chain a call names
alignas(16) static unsigned char g_dmas[0x100];

int main(int, char **argv) {
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    sly2_host_dma_register_region(g_buffer, sizeof g_buffer);
    sly2_host_dma_register_region(g_data, sizeof g_data);
    sly2_host_dma_register_region(g_subroutine, sizeof g_subroutine);
    sly2_host_gif_attach(Sink, nullptr);
    sly2_host_mmio_start();

    g_data[0] = 0xD0; g_data[1] = 0xD1; g_data[2] = 0xD2; g_data[3] = 0xD3;
    new (g_dmas) DMAS;  // the compiler-made constructor (retail's __4DMAS)
    AllocStatic__4DMASiP2QW(g_dmas, 64, g_buffer);
    uint64_t own[2] = {0xA0, 0xA1};
    const char *scenario = argv[1];
    if (!strcmp(scenario, "cnt_ref_end")) {
        AddDmaCnt__4DMAS(g_dmas);
        AppendPacketQuadwords(g_dmas, 1, own);
        AddDmaRefs__4DMASiP2QW(g_dmas, 2, g_data);
        AddDmaEndTag(g_dmas);
    } else if (!strcmp(scenario, "call_ret")) {
        // the subroutine: one cnt run and a ret
        uint64_t *sub = g_subroutine;
        sub[0] = 0x10000001; sub[1] = 0; sub[2] = 0xB0; sub[3] = 0xB1; sub[4] = 0x60000000; sub[5] = 0;
        AddDmaCallTag(g_dmas, g_subroutine);
        AddDmaCnt__4DMAS(g_dmas);
        AppendPacketQuadwords(g_dmas, 1, own);
        AddDmaEndTag(g_dmas);
    }
    unsigned count = 0;
    void *first = nullptr;
    DetachPacketBuffer(g_dmas, &count, &first);
    volatile uint32_t *gif = static_cast<volatile uint32_t *>(sceDmaGetChan(2));
    _SendDmaChain(const_cast<uint32_t *>(gif), first);
    for (int attempt = 0; attempt < 2000 && (*gif & 0x100); attempt++) std::this_thread::sleep_for(std::chrono::milliseconds(1));
    sly2_host_mmio_stop();
    for (auto &run : g_runs) { for (uint64_t word : run) printf("%llx ", (unsigned long long)word); printf("| "); }
    printf("(%zu runs)\n", g_runs.size());
    return 0;
}
"""

EXPECTED = {
    "cnt_ref_end": "a0 a1 | d0 d1 d2 d3 | (2 runs)",
    "call_ret": "b0 b1 | a0 a1 | (2 runs)",
}


def channel_table_unit(staged):
    """A unit of just the table of the DMA channels' register blocks, as staging wrote it into the SDK's data file."""
    for path in sorted((staged / "src" / "data").glob("*.cpp")):
        lines = [line for line in path.read_text().splitlines() if line.startswith("DMACHANNEL *g_apdmachanRegisters[")]
        if lines:
            return '#include "types.h"\n#include "dmachannel.h"\n#include "sly2_host_mmio.h"\n' + "\n".join(lines) + "\n"
    return None


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang"),
                     "needs a sly2-decomp checkout and clang")
class DmaGameCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST),
                                             sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        report = stage_sly2.stage(source, cls.build / "stage", classified)
        staged = Path(report["staged_root"])
        mini = cls.build / "mini"
        (mini / "src").mkdir(parents=True)
        os.symlink(staged / "include", mini / "include")
        table = channel_table_unit(staged)
        assert table is not None, "staging did not write the DMA channel table"
        (mini / "src" / "data").mkdir()
        (mini / "src" / "data" / "dma_channels.cpp").write_text(table)
        for unit in UNITS:
            (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(staged / "src" / unit, mini / "src" / unit)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        result = link_report.analyse(empty, mini, cls.build / "objects", set())
        assert not result["failed"], result["failed"]
        link_report.write_aliases(str(cls.build / "aliases.c"), result)
        (cls.build / "program.cpp").write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(HOST), "-I", str(HOST / "include")]
        steps = [["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
                 ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")]]
        for name in ("mmio", "kernel", "dma_address", "vif1", "vu1", "trap", "dmas_virtual"):
            steps.append(["clang++", "-std=c++20", "-w", "-c", *include, str(HOST / (name + ".cpp")), "-o", str(cls.build / (name + ".o"))])
        for step in steps:
            done = subprocess.run(step, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in (cls.build / "objects").rglob("*.o"))
        done = subprocess.run(["clang++", *objects, *(str(cls.build / name) for name in ("aliases.o", "program.o", "mmio.o", "kernel.o", "dma_address.o", "vif1.o", "vu1.o", "trap.o", "dmas_virtual.o")),
                               "-o", str(cls.build / "game_dma")], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.build / "game_dma"), name], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_a_chain_the_game_builds_with_cnt_ref_and_end_reaches_the_sink(self):
        self.assertEqual(self.run_scenario("cnt_ref_end"), EXPECTED["cnt_ref_end"])

    def test_a_call_the_game_builds_runs_the_subroutine_and_returns(self):
        self.assertEqual(self.run_scenario("call_ret"), EXPECTED["call_ret"])


if __name__ == "__main__":
    unittest.main()

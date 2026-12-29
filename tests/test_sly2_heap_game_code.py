# SPDX-License-Identifier: AGPL-3.0-or-later
"""The game's own heap allocator, built from the staged decompilation with its addresses typed, on the host heap.

Needs a sly2-decomp checkout (OPENTHIEVIUS_SOURCE_SLY2 or ../sly2-decomp) and clang. src/memcard-memory's software heap (growing up),
stack heap (growing down, with saved tops) and __builtin_new run over the block port/sly2/host/heap.cpp makes and registers with the DMA.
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

UNITS = ["memcard-memory/memcard_memory_1ae150.cpp", "rwm/NewSema_file.cpp"]
HEAP_DEFINES = {"g_2f6380", "g_2f6384", "g_2f6388", "B_002F638C", "g_2f639c", "g_critsectBackMemory", "g_apbBackMemoryMark"}  # port/sly2/host/heap.cpp

PROGRAM = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "dma_address.h"
#include "heap.h"
#include "kernel.h"

extern "C" {
struct Request { int size; int alignment; };
void InitHeap(void);
intptr_t GetFreeHeapBytes(void);
intptr_t PvAllocSwImpl__Fi(Request *);
intptr_t AllocateZeroedFrontMemory(Request *);
intptr_t PvAllocSwCopyImpl__FiPv(Request *, void *);
void FreeSw__Fv(void);
intptr_t AllocateBackMemory(Request *);
intptr_t AllocateZeroedBackMemory(Request *);
void PushBackMemoryMark(void);
void PopBackMemoryMark(void);
intptr_t CStackFrame_Construct(intptr_t);
void CStackFrame_Destructor(intptr_t, int);
extern intptr_t g_2f6380, g_2f6384, g_2f6388;
}
void *__builtin_new(unsigned size);

static bool Inside(intptr_t pointer) {
    return pointer >= (intptr_t)sly2_host_heap_begin() && pointer < (intptr_t)sly2_host_heap_end();
}

int main(int, char **argv) {
    const char *scenario = argv[1];
    sly2_host_adopt_main_thread(SLY2_HOST_DEFAULT_MAIN_PRIORITY);
    InitHeap();
    const intptr_t begin = (intptr_t)sly2_host_heap_begin(), end = (intptr_t)sly2_host_heap_end();
    if (!strcmp(scenario, "init")) {
        printf("cursors at the ends %d %d, free %d\n", g_2f6384 == begin && g_2f6380 == begin, g_2f6388 == end, GetFreeHeapBytes() == end - begin);
        printf("heap is %u bytes, 16-aligned %d\n", SLY2_HOST_HEAP_SIZE, begin % 16 == 0);
    } else if (!strcmp(scenario, "software")) {
        Request first = {100, 16}, second = {64, 64}, third = {1, 4}, none = {0, 16};
        intptr_t a = PvAllocSwImpl__Fi(&first), b = PvAllocSwImpl__Fi(&second), c = PvAllocSwImpl__Fi(&third);
        printf("first inside %d aligned %d at start %d\n", Inside(a), a % 16 == 0, a == begin);
        printf("second aligned to 64 %d after the first %d, third after second %d\n", b % 64 == 0, b >= a + 100, c >= b + 64);
        printf("nothing: %ld, free shrank %d\n", (long)PvAllocSwImpl__Fi(&none), GetFreeHeapBytes() < end - begin);
        memset((void *)a, 0xAB, 100);
        FreeSw__Fv();
        Request again = {32, 16};
        printf("after FreeSw the same place %d\n", PvAllocSwImpl__Fi(&again) == a);
        memset((void *)a, 0xCD, 32);
        FreeSw__Fv();
        Request clear = {32, 16};
        intptr_t cleared = AllocateZeroedFrontMemory(&clear);
        int zero = 1;
        for (int i = 0; i < 32; i++) zero &= ((unsigned char *)cleared)[i] == 0;
        printf("clear: same place %d zeroed %d\n", cleared == a, zero);
        char source[8] = {1, 2, 3, 4, 5, 6, 7, 8};
        Request copy = {8, 16};
        intptr_t copied = PvAllocSwCopyImpl__FiPv(&copy, source);
        printf("copy: %d%d%d%d%d%d%d%d\n", ((char *)copied)[0], ((char *)copied)[1], ((char *)copied)[2], ((char *)copied)[3], ((char *)copied)[4], ((char *)copied)[5], ((char *)copied)[6], ((char *)copied)[7]);
        void *made = __builtin_new(100);
        printf("new: inside %d aligned %d\n", Inside((intptr_t)made), (intptr_t)made % 16 == 0);
    } else if (!strcmp(scenario, "stack")) {
        Request first = {100, 16}, second = {64, 64};
        intptr_t a = AllocateBackMemory(&first), b = AllocateBackMemory(&second);
        printf("first below the end %d inside %d aligned %d\n", a + 100 <= end, Inside(a), a % 16 == 0);
        printf("second below the first %d aligned to 64 %d\n", b + 64 <= a, b % 64 == 0);
        intptr_t before = g_2f6388;
        PushBackMemoryMark();
        Request inside = {256, 16};
        intptr_t c = AllocateBackMemory(&inside);
        printf("pushed: below %d\n", c + 256 <= before);
        PopBackMemoryMark();
        printf("popped: top restored %d\n", g_2f6388 == before);
        intptr_t frame = CStackFrame_Construct(0x1234);
        Request again = {16, 16};
        AllocateBackMemory(&again);
        CStackFrame_Destructor(frame, 0);
        printf("frame: returned its argument %d top restored %d\n", frame == 0x1234, g_2f6388 == before);
        for (int i = 0; i < 16; i++) *((char *)b + i) = 0x55;
        Request clear = {16, 16};
        intptr_t cleared = AllocateZeroedBackMemory(&clear);
        int zero = 1;
        for (int i = 0; i < 16; i++) zero &= ((unsigned char *)cleared)[i] == 0;
        printf("clear: zeroed %d inside %d\n", zero, Inside(cleared));
    } else if (!strcmp(scenario, "dma")) {
        Request request = {256, 16};
        intptr_t software = PvAllocSwImpl__Fi(&request), stack = AllocateBackMemory(&request);
        uint32_t soft_address = sly2_host_dma_address((void *)software), stack_address = sly2_host_dma_address((void *)stack);
        printf("addresses fit in 31 bits %d %d, distinct %d\n", soft_address < 0x70000000u, stack_address < 0x70000000u, soft_address != stack_address);
        printf("round trip %d %d\n", sly2_host_dma_pointer(soft_address) == (void *)software, sly2_host_dma_pointer(stack_address) == (void *)stack);
        printf("stack heap above software heap by the same distance %d\n", stack_address - soft_address == (uint32_t)(stack - software));
    }
    return 0;
}
"""

EXPECTED = {
    "init": ["cursors at the ends 1 1, free 1", "heap is 29360128 bytes, 16-aligned 1"],
    "software": ["first inside 1 aligned 1 at start 1", "second aligned to 64 1 after the first 1, third after second 1",
                 "nothing: 0, free shrank 1", "after FreeSw the same place 1", "clear: same place 1 zeroed 1", "copy: 12345678",
                 "new: inside 1 aligned 1"],
    "stack": ["first below the end 1 inside 1 aligned 1", "second below the first 1 aligned to 64 1", "pushed: below 1",
              "popped: top restored 1", "frame: returned its argument 1 top restored 1", "clear: zeroed 1 inside 1"],
    "dma": ["addresses fit in 31 bits 1 1, distinct 1", "round trip 1 1", "stack heap above software heap by the same distance 1"],
}


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(source_checkout() and shutil.which("clang++") and shutil.which("clang"),
                     "needs a sly2-decomp checkout and clang")
class HeapGameCodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST),
                                             sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        report = stage_sly2.stage(source, cls.build / "stage", classified)
        assert report["unit_rewrites"].get("typed edits", 0) >= 1, "the allocator's typed edits did not apply: %s" % report["unit_rewrites"]
        staged = Path(report["staged_root"])
        mini = cls.build / "mini"
        (mini / "src").mkdir(parents=True)
        os.symlink(staged / "include", mini / "include")
        for unit in UNITS:
            (mini / "src" / unit).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(staged / "src" / unit, mini / "src" / unit)
        empty = cls.build / "empty"
        (empty / "src").mkdir(parents=True)
        result = link_report.analyse(empty, mini, cls.build / "objects", set())
        assert not result["failed"], result["failed"]
        link_report.write_aliases(str(cls.build / "aliases.c"), result)
        result["missing"] = [row for row in result["missing"]
                             if not row["symbol"].startswith("sly2_host_") and row["symbol"] not in HEAP_DEFINES]
        link_report.write_stubs(str(cls.build / "stubs.c"), result, placeholders=True)
        (cls.build / "program.cpp").write_text(PROGRAM)
        include = ["-I", str(staged / "include"), "-I", str(HOST), "-I", str(HOST / "include")]
        jobs = [["clang", "-c", "-w", "-x", "c", str(cls.build / "aliases.c"), "-o", str(cls.build / "aliases.o")],
                ["clang", "-c", "-w", "-x", "c", str(cls.build / "stubs.c"), "-o", str(cls.build / "stubs.o")],
                ["clang++", "-std=c++20", "-w", "-c", *include, str(cls.build / "program.cpp"), "-o", str(cls.build / "program.o")]]
        names = ["aliases.o", "stubs.o", "program.o"]
        for name in ("heap", "dma_address", "vif1", "vu1", "mmio", "kernel", "trap"):
            jobs.append(["clang++", "-std=c++20", "-w", "-c", *include, str(HOST / (name + ".cpp")), "-o", str(cls.build / (name + ".o"))])
            names.append(name + ".o")
        for job in jobs:
            done = subprocess.run(job, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr[:2000]
        objects = sorted(str(path) for path in (cls.build / "objects").rglob("*.o"))
        done = subprocess.run(["clang++", *objects, *(str(cls.build / name) for name in names), "-o", str(cls.build / "game_heap")],
                              capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def run_scenario(self, name):
        done = subprocess.run([str(self.build / "game_heap"), name], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr[-300:])
        return done.stdout.splitlines()

    def test_the_start_up_takes_the_range_from_the_host_heap(self):
        self.assertEqual(self.run_scenario("init"), EXPECTED["init"])

    def test_the_software_heap_grows_up_and_frees_to_its_start(self):
        self.assertEqual(self.run_scenario("software"), EXPECTED["software"])

    def test_the_stack_heap_grows_down_and_gives_back_what_a_frame_took(self):
        self.assertEqual(self.run_scenario("stack"), EXPECTED["stack"])

    def test_what_the_game_allocates_has_a_dma_address(self):
        self.assertEqual(self.run_scenario("dma"), EXPECTED["dma"])


if __name__ == "__main__":
    unittest.main()

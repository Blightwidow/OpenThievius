# SPDX-License-Identifier: AGPL-3.0-or-later
"""The port's host PumpCd (port/sly2/host/stream_services.cpp): a stream set up as FOpenSector leaves it, over a fake disc whose byte at i is a
function of i, must hand the reader every byte of the file once, in order, in pieces of at most 0x1000, through a ring of two slots smaller than
the file. Needs a sly2-decomp checkout (the file includes the staged headers) and clang++."""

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
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

PROGRAM = r"""
#include "stream_services.cpp"
#include <stdio.h>
#include <new>

static const int kFileBytes = 0x5800;  // 11 sectors' worth of 0x800: more than the two 0x2000 slots hold
static unsigned char disc_byte(long index) { return (unsigned char)((index * 7 + (index >> 8)) & 0xFF); }

// the game's own stream virtuals, which no scenario here calls
void BufferedFileStream_Pump(BufferedFileStream*) {}
void BufferedFileStream_Close(BufferedFileStream*) {}

extern "C" {
int sceCdGetReadPos(void) { return 0; }
int sceCdSync(int) { return 0; }
int sceCdGetError(void) { return 0; }
void ReadCdDirect__FUiUiPv(unsigned lsn, unsigned sectors, void* buffer, int) {
    for (unsigned i = 0; i < sectors * 0x800; ++i) ((unsigned char*)buffer)[i] = disc_byte((long)lsn * 0x800 + i);
}
}

static unsigned char g_buffer[0x4040] __attribute__((aligned(64)));

int main() {
    BufferedFileStream* stream = new (new char[sizeof(BufferedFileStream)]) BufferedFileStream;
    stream->pbBuffer = (sptr)g_buffer;
    stream->cbBuffer = 0x4000;
    stream->fd = -1;
    // what FOpenSector__14BufferedStreamUiUi leaves: sector 0, the file's length, the ring of two
    stream->field_0x50 = 0;
    stream->field_0x48 = kFileBytes;
    stream->next = g_buffer;
    stream->nextCount = 0;
    stream->field_0x40 = stream->field_0x44 = stream->field_0x4C = stream->field_0x58 = stream->field_0x5C = 0;
    stream->field_0x54 = 2;
    stream->field_0x60 = 1;
    long total = 0;
    int pieces = 0, bad = 0, biggest = 0;
    while (total < kFileBytes && pieces < 100) {
        PumpCd__14BufferedStream(stream);
        if (stream->nextCount == 0) break;
        if (stream->nextCount > biggest) biggest = stream->nextCount;
        for (int i = 0; i < stream->nextCount; ++i)
            if (stream->next[i] != disc_byte(total + i)) ++bad;
        total += stream->nextCount;
        ++pieces;
    }
    printf("total %ld bad %d biggest %d\n", total, bad, biggest);
    return 0;
}
"""


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(source_checkout() and shutil.which("clang++"), "needs a sly2-decomp checkout and clang++")
class StreamServicesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST), sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        staged = Path(stage_sly2.stage(source, cls.build / "stage", classified)["staged_root"])
        (cls.build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-w", "-I", str(staged / "include"), "-I", str(HOST), str(cls.build / "program.cpp"),
                   "-o", str(cls.build / "program")]
        done = subprocess.run(command, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def test_every_byte_arrives_in_order(self):
        done = subprocess.run([str(self.build / "program")], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "total %d bad 0 biggest 4096" % 0x5800)


if __name__ == "__main__":
    unittest.main()

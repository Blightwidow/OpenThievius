// SPDX-License-Identifier: AGPL-3.0-or-later
// func_001BE398 on a host: the set-up of one of the world's two 128 x 128 window targets (AllocSwBuffers calls it for each). The decompilation's
// draft (nonmatching/rog-path) differs from retail in the arguments of its two DMAS_DetachCopyPermanent calls and writes a pointer into a 4-byte field,
// so this follows retail's instructions instead: what it computes is the GS's texture word for the target, and two permanent GIF packets, the
// first drawing the target's strip and the second selecting it.
//
// The record's words at 0x10 and 0x14 (and 0x18, 0x1C) are, in retail, the quadword count and the address of each packet; the decompilation's
// header names the first pair originX and originY. The readers (func_001BE6F0 hands them to AddVifDirect) use the address as a DMA tag address, so a
// host stores the packet's DMA address (dma_address.h) in the 4-byte field, as a tag holds it.

#include <cstdint>

#include "dma_address.h"
#include "gifs.h"
#include "rogwindow.h"
#include "zpr.h"

extern "C" {
int AllocZpr(ZPR* zpr, int count);
int NLog2__FUi(unsigned value);
void AllocStatic__4DMASiP2QW(DMAS* dmas, int count, QW* buffer);
void PackAD__4GIFSll(GIFS* gifs, s64 address, s64 data);
void PackXYZ__4GIFSiii(GIFS* gifs, int x, int y, s64 z);
void AddPrimEnd__4GIFS(GIFS* gifs);
void DMAS_DetachCopyPermanent(DMAS* dmas, int* quadwords, void** source, void** copy);
}

namespace {

constexpr int kTarget = 0x80;
constexpr int kBufferQuadwords = 0x40;
constexpr int kCentre = 0x800;
constexpr unsigned kRegisterPack = 0xE;  // A+D
constexpr int kStripStep = 0x20;

// A packet's quadword count and DMA address in the record: the count is a whole word, the address is held in the word after it.
void DetachPacket(GIFS* gifs, char* record, int offset) {
    int* quadwords = reinterpret_cast<int*>(record + offset);
    int* address = reinterpret_cast<int*>(record + offset + 4);
    void* copy = nullptr;
    DMAS_DetachCopyPermanent(gifs, quadwords, nullptr, &copy);
    *address = static_cast<int>(sly2_host_dma_address(copy));
}

}  // namespace

extern "C" void func_001BE398(ROGWINDOW* window, ZPR* pool) {
    char* record = reinterpret_cast<char*>(window);
    int* width = reinterpret_cast<int*>(record);
    int* height = reinterpret_cast<int*>(record + 4);
    auto* texture = reinterpret_cast<int64_t*>(record + 8);
    *width = kTarget;
    *height = kTarget;
    const int address = AllocZpr(pool, 0x100);
    int64_t word = *texture;
    word = (word & ~0x3FFFLL) | (address & 0x3FFF);
    word = (word & static_cast<int64_t>(0xFFFFFFFFFFF03FFFULL)) | 0x8000;
    word &= static_cast<int64_t>(0xFFFFFFFFFC0FFFFFULL);
    *texture = word;
    word = (word & static_cast<int64_t>(0xFFFFFFFFC3FFFFFFULL)) | (static_cast<int64_t>(NLog2__FUi(*width) & 0xF) << 26);
    *texture = word;
    word = (word & ~(0xFLL << 30)) | (static_cast<int64_t>(NLog2__FUi(*height) & 0xF) << 30) | (0x8000LL << 19);
    *texture = word;
    // the pool's word 8 is the end of its blocks (InitZpr's third argument, an integer retail's header types as a pointer)
    const int poolEnd = static_cast<int>(reinterpret_cast<intptr_t>(pool->field_0x8));
    const int base = (poolEnd - 0x100) >> 5;

    GIFS gifs;
    QW buffer[kBufferQuadwords];
    const int x0 = kCentre - *width / 2;
    const int y0 = kCentre - *height / 2;
    int x = x0;
    AllocStatic__4DMASiP2QW(&gifs, kBufferQuadwords, buffer);
    gifs.AddPrimPack(0, 1, kRegisterPack);
    const int span = *width > 0x40 ? *width : 0x40;
    PackAD__4GIFSll(&gifs, 0x4C, (address >> 5) | (static_cast<int64_t>(span / 0x40) << 16));
    PackAD__4GIFSll(&gifs, 0x4E, base | 0x30000000);
    PackAD__4GIFSll(&gifs, 0x18, (x0 * 0x10) | (static_cast<int64_t>(y0 * 0x10) << 32));
    PackAD__4GIFSll(&gifs, 0x40, (static_cast<int64_t>(*width - 1) << 16) | (static_cast<int64_t>(*height - 1) << 48));
    PackAD__4GIFSll(&gifs, 0x47, 0x30000);
    PackAD__4GIFSll(&gifs, 1, 0);
    gifs.AddPrimPack(6, 1, 5);
    do {
        PackXYZ__4GIFSiii(&gifs, x * 0x10, y0 * 0x10, 0);
        x += kStripStep;
        PackXYZ__4GIFSiii(&gifs, x * 0x10, (y0 + *height) * 0x10, 0);
    } while (x < x0 + *width);
    AddPrimEnd__4GIFS(&gifs);
    DetachPacket(&gifs, record, 0x10);

    AllocStatic__4DMASiP2QW(&gifs, kBufferQuadwords, buffer);
    gifs.AddPrimPack(0, 1, kRegisterPack);
    PackAD__4GIFSll(&gifs, 6, *texture);
    PackAD__4GIFSll(&gifs, 0x14, 0x60);
    PackAD__4GIFSll(&gifs, 8, 5);
    AddPrimEnd__4GIFS(&gifs);
    DetachPacket(&gifs, record, 0x18);
}

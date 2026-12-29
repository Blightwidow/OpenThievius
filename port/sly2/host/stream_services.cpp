// SPDX-License-Identifier: AGPL-3.0-or-later
// Host version of PumpCd__14BufferedStream (0x1849A0), the refill of a binary stream that reads the disc itself. The function stays assembly in the
// decompilation (the draft in nonmatching/bis_1849a0 does not match), and a host body in src/ would be equivalent C, so the port carries it here.
//
// The stream's ring: `count` slots of `chunk` bytes inside the buffer (cbBuffer / count, rounded down to 0x8000 when it is over that, else to 0x800).
// `filled` slots hold data (or are being read), `current` is the slot being consumed, `next` the slot last queued for a read. A read is queued with
// ReadCdDirect and tracked by `request` (its size, 0 when none), `done` (bytes arrived) and `base` (bytes of an earlier attempt already in). Each
// call advances the read position past what the reader used, moves on to the next slot when the position has reached its end, completes or retries
// the running read, queues the next one while a slot is free and data is left (`remaining`), and sets nextCount to the readable bytes in the current
// slot, at most 0x1000, looping while nothing is readable and data is left. The disc reads here finish at once (cd_services.h), so a queued read is
// complete the next time it is looked at.

#include "bislayout.h"
#include "cd_services.h"

extern "C" void ReadCdDirect__FUiUiPv(unsigned lsn, unsigned csec, void* buffer, int stream);

// The load request reads the level into one 0xD8000-byte region at 0x2F7980 (ExecuteSwLoadRequest: BufferedStream_ConstructFromBuffer(&stream, 0xD8000,
// B_002F7980, 0)). Retail's data names buffers inside it under symbols of their own, B_00303980 (the MPEG decoder's frame buffers, 0xC000 in) and
// g_adrawentry (0xBC000 in), so they are the same memory here, not placeholders of 0x1000 bytes that the read would run over.
extern "C" {
alignas(64) unsigned char B_002F7980[0xD8000];
}
#if defined(__APPLE__)
#define SLY2_SYMBOL(name) "_" #name
#else
#define SLY2_SYMBOL(name) #name
#endif
#define SLY2_DATA_ALIAS(name, target, offset) \
    __asm__(".globl " SLY2_SYMBOL(name) "\n.set " SLY2_SYMBOL(name) ", " SLY2_SYMBOL(target) "+" #offset)
SLY2_DATA_ALIAS(B_00303980, B_002F7980, 0xC000);
SLY2_DATA_ALIAS(g_adrawentry, B_002F7980, 0xBC000);

// The loading screen's frame buffers (SetFrameBufferMode case 2): both frames' GIF buffers (0x1800 each) and VIF buffers (0x800 each) in 0x4000 bytes from
// 0x3CF980, up to the next symbol, g_bufmode. A placeholder of 0x1000 bytes would be written over into the symbols after it (the logo's part table).
extern "C" {
alignas(64) unsigned char B_003CF980[0x4000];
}

// The file stream's virtuals: retail's table has BufferedFileStream_Pump in slot 1 and BufferedFileStream_Close in slot 2 (the staged bislayout.h declares the
// overrides). They call the decompilation's own functions.
extern "C" void BufferedFileStream_Pump(BufferedFileStream* stream);
extern "C" void BufferedFileStream_Close(BufferedFileStream* stream);
void BufferedFileStream::Refill() { BufferedFileStream_Pump(this); }
void BufferedFileStream::Close() { BufferedFileStream_Close(this); }

namespace {

int ChunkOf(int quotient) { return quotient > 0x8000 ? (quotient & -0x8000) : (quotient & -0x800); }

}  // namespace

void PumpCd__14BufferedStream(void* object) {
    BufferedFileStream* stream = static_cast<BufferedFileStream*>(object);
    // the cd read's fields, by their retail offsets (bislayout.h names the ones the other functions use)
    int& done = stream->cbArrived;
    int& request = stream->cbRequested;
    int& remaining = stream->cbLeft;
    int& base = stream->ibRetry;
    int& lsn = stream->lsn;
    int& count = stream->cslot;
    int& filled = stream->cslotFilled;
    int& current = stream->islotRead;
    int& next = stream->islotFill;
    const sptr buffer = stream->pbBuffer;

    sptr position = reinterpret_cast<sptr>(stream->next) + stream->nextCount;  // past what the reader used
    stream->nextCount = 0;
    const int chunk = ChunkOf(stream->cbBuffer / count);
    if (filled > 0) {
        const int following = current + 1;
        if (position == buffer + static_cast<sptr>(following) * chunk) {  // the reader reached the end of the slot: on to the next one
            const int slot = following % count;
            filled--;
            current = slot;
            position = buffer + static_cast<sptr>(slot) * chunk;
        }
    }
    do {
        if (request > 0) {
            int read_position = sceCdGetReadPos() + base;
            if (read_position >= request) read_position = request;
            if (done < read_position) {
                done = read_position;
            } else if (sceCdSync(1) == 0) {
                if (sceCdGetError() == 0) {  // the read is complete
                    done = request;
                    lsn += request / 0x800;
                    remaining -= request;
                    request = 0;
                    base = 0;
                } else {  // it failed: read the rest again from where it stopped
                    const int offset = done;
                    base = offset;
                    ReadCdDirect__FUiUiPv(static_cast<unsigned>(lsn + offset / 0x800), static_cast<unsigned>((request - offset + 0x7FF) & ~0x7FF) >> 11,
                                          reinterpret_cast<void*>(buffer + static_cast<sptr>(next) * chunk + offset), 0);
                }
            }
        }
        if (filled < count && request == 0 && remaining > 0) {  // queue the next slot's read
            done = 0;
            const int length = remaining >= chunk ? chunk : remaining;
            request = length;
            const int slot = (next + 1) % count;
            filled++;
            next = slot;
            ReadCdDirect__FUiUiPv(static_cast<unsigned>(lsn), static_cast<unsigned>((length + 0x7FF) & ~0x7FF) >> 11,
                                  reinterpret_cast<void*>(buffer + static_cast<sptr>(slot) * chunk), 0);
        }
        if (filled == 0) {
            stream->nextCount = 0;
        } else {
            const int limit = filled == 1 ? done : chunk;  // the slot being read only has what arrived
            int readable = limit - static_cast<int>(position - (buffer + static_cast<sptr>(current) * chunk));
            if (readable > 0xFFF) readable = 0x1000;
            stream->nextCount = readable;
        }
    } while (stream->nextCount == 0 && remaining > 0);
    stream->next = reinterpret_cast<u8*>(position);
}

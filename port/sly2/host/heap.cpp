// SPDX-License-Identifier: AGPL-3.0-or-later
// The game's heap for a 64-bit host: see heap.h.

#include "heap.h"

#include <cstdlib>
#include <cstring>
#include <mutex>

#include "dma_address.h"

#if __has_feature(address_sanitizer)
#include <sanitizer/asan_interface.h>
#endif

namespace {
std::mutex g_mutex;
void* g_block = nullptr;
}  // namespace

extern "C" {

// the allocator's state, typed as staging's edits of src/memcard-memory declare it
intptr_t g_2f6380;       // the start of the software heap (FreeSw goes back to it)
intptr_t g_2f6384;       // the software heap's cursor, growing up
intptr_t g_2f6388;       // the stack heap's cursor, growing down
intptr_t B_002F638C;     // the top of the range
int g_2f639c;            // the depth of the stack heap's saved tops
char g_critsectBackMemory[0x40];   // its critical section (a thread and a semaphore: InitCritSect fills it)
intptr_t g_apbBackMemoryMark[SLY2_HOST_HEAP_SAVED_TOPS];  // the saved tops

void* sly2_host_heap_begin(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (g_block == nullptr) {
        g_block = std::aligned_alloc(4096, SLY2_HOST_HEAP_SIZE);
        if (g_block == nullptr) std::abort();
        std::memset(g_block, 0, SLY2_HOST_HEAP_SIZE);
        sly2_host_dma_register_region(g_block, SLY2_HOST_HEAP_SIZE);
    }
    return g_block;
}

void* sly2_host_heap_end(void) { return static_cast<char*>(sly2_host_heap_begin()) + SLY2_HOST_HEAP_SIZE; }

int sly2_host_heap_allocated([[maybe_unused]] void* memory, [[maybe_unused]] int size) {
#if __has_feature(address_sanitizer)
    constexpr int kGuard = 64;
    const int rounded = (size + 15) & ~15;
    ASAN_UNPOISON_MEMORY_REGION(memory, size);
    // Memory from the back lies against the last piece taken there, so only the bytes that round the size up are guarded: the caller of the back
    // leaves the returned count alone.
    ASAN_POISON_MEMORY_REGION(static_cast<char*>(memory) + ((size + 7) & ~7), rounded - ((size + 7) & ~7));
    return kGuard;
#else
    return 0;
#endif
}

void sly2_host_heap_slot_taken([[maybe_unused]] void* slot, [[maybe_unused]] int size) {
#if __has_feature(address_sanitizer)
    ASAN_UNPOISON_MEMORY_REGION(slot, size);
#endif
}

void sly2_host_heap_freed([[maybe_unused]] void* from, [[maybe_unused]] void* to) {
#if __has_feature(address_sanitizer)
    ASAN_POISON_MEMORY_REGION(from, static_cast<char*>(to) - static_cast<char*>(from));
#endif
}

void sly2_host_heap_reset(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_block = nullptr;
}

}  // extern "C"

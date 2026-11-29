// SPDX-License-Identifier: AGPL-3.0-or-later
// Variable arguments as the PS2 passes them: see include/sly2_host_varargs.h.
#include <stdint.h>
#include <string.h>

#include "sly2_host_varargs.h"

namespace {

constexpr int ringSize = 8;

uint64_t *NextSlots() {
    static thread_local uint64_t ring[ringSize][SLY2_HOST_ARGUMENT_SLOTS];
    static thread_local int next = 0;
    uint64_t *slots = ring[next];
    next = (next + 1) % ringSize;
    memset(slots, 0, sizeof ring[0]);
    return slots;
}

}  // namespace

extern "C" char *sly2_host_pointer_slots(__builtin_va_list arguments) {
    uint64_t *slots = NextSlots();
    for (int index = 0; index < SLY2_HOST_ARGUMENT_SLOTS; index++) slots[index] = __builtin_va_arg(arguments, uint64_t);
    return reinterpret_cast<char *>(slots);
}

extern "C" char *sly2_host_format_slots(const void *format, __builtin_va_list arguments) {
    uint64_t *slots = NextSlots();
    int used = 0;
    auto take = [&](uint64_t value) {
        if (used < SLY2_HOST_ARGUMENT_SLOTS) slots[used++] = value;
    };
    const char *cursor = static_cast<const char *>(format);
    while (cursor != nullptr && *cursor != '\0') {
        if (*cursor++ != '%') continue;
        while (*cursor != '\0' && strchr("-+ #0", *cursor)) cursor++;
        if (*cursor == '*') {
            take(static_cast<uint64_t>(static_cast<int64_t>(__builtin_va_arg(arguments, int))));
            cursor++;
        }
        while (*cursor >= '0' && *cursor <= '9') cursor++;
        if (*cursor == '.') {
            cursor++;
            if (*cursor == '*') {
                take(static_cast<uint64_t>(static_cast<int64_t>(__builtin_va_arg(arguments, int))));
                cursor++;
            }
            while (*cursor >= '0' && *cursor <= '9') cursor++;
        }
        int longs = 0;
        while (*cursor == 'l' || *cursor == 'h' || *cursor == 'z' || *cursor == 'L') {
            if (*cursor == 'l' || *cursor == 'z') longs++;
            cursor++;
        }
        switch (*cursor) {
            case 'd': case 'i':
                take(longs >= 2 ? static_cast<uint64_t>(__builtin_va_arg(arguments, long long))
                     : longs == 1 ? static_cast<uint64_t>(__builtin_va_arg(arguments, long))
                                  : static_cast<uint64_t>(static_cast<int64_t>(__builtin_va_arg(arguments, int))));
                break;
            case 'u': case 'x': case 'X': case 'o': case 'c':
                take(longs >= 2 ? static_cast<uint64_t>(__builtin_va_arg(arguments, unsigned long long))
                     : longs == 1 ? static_cast<uint64_t>(__builtin_va_arg(arguments, unsigned long))
                                  : static_cast<uint64_t>(__builtin_va_arg(arguments, unsigned int)));
                break;
            case 's': case 'p': case 'n':
                take(reinterpret_cast<uintptr_t>(__builtin_va_arg(arguments, void *)));
                break;
            case 'e': case 'E': case 'f': case 'F': case 'g': case 'G': case 'a': case 'A': {
                double value = __builtin_va_arg(arguments, double);
                uint64_t bits;
                memcpy(&bits, &value, sizeof bits);
                take(bits);
                break;
            }
            default:
                break;  // "%%", or a conversion this does not know: no argument
        }
        if (*cursor != '\0') cursor++;
    }
    return reinterpret_cast<char *>(slots);
}

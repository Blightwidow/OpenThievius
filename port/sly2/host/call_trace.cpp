// SPDX-License-Identifier: AGPL-3.0-or-later
// Call trace of the game's functions. The units are compiled with -finstrument-functions when SLY2_TRACE_CALLS is set in the
// environment of the build (tools/link_report.py compile_unit); every function entry then lands here. The trace keeps the order in
// which functions are first called and how often each is, which says how far the boot path goes without editing the decompilation.

#include "call_trace.h"

#include <dlfcn.h>
#include <fcntl.h>
#include <unistd.h>

#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>

namespace {

struct Entry {
    void* function = nullptr;
    unsigned long calls = 0;
    unsigned long first_at_frame = 0;
};

// Built on first use and never destroyed: the hook runs from the game's own static initialisers, before and after this file's.
struct Trace {
    std::mutex mutex;
    std::unordered_map<void*, size_t> index;
    std::vector<Entry> entries;  // in the order of the first call
    unsigned long frame = 0;
};

// The game's own C library is instrumented too (it defines memcpy, fprintf...), so the recorder's calls into it would re-enter the hook.
thread_local bool t_inside = false;

Trace& State() {
    static Trace* trace = new Trace;
    return *trace;
}

std::string NameOf(void* function) {
    Dl_info symbol{};
    if (dladdr(function, &symbol) == 0 || symbol.dli_sname == nullptr) return "?";
    return symbol.dli_sname;
}

}  // namespace

extern "C" {

__attribute__((no_instrument_function)) void __cyg_profile_func_enter(void* function, void*) {
    if (t_inside) return;
    t_inside = true;
    Trace& trace = State();
    std::lock_guard<std::mutex> lock(trace.mutex);
    const auto found = trace.index.find(function);
    if (found != trace.index.end()) {
        ++trace.entries[found->second].calls;
    } else {
        trace.index.emplace(function, trace.entries.size());
        trace.entries.push_back({function, 1, trace.frame});
    }
    t_inside = false;
}

__attribute__((no_instrument_function)) void __cyg_profile_func_exit(void*, void*) {}

void sly2_host_call_trace_frame(void) {
    Trace& trace = State();
    std::lock_guard<std::mutex> lock(trace.mutex);
    ++trace.frame;
}

int sly2_host_call_trace_dump(const char* path) {
    t_inside = true;  // nothing this thread calls from here on is recorded
    std::vector<Entry> entries;
    {
        Trace& trace = State();
        std::lock_guard<std::mutex> lock(trace.mutex);
        entries = trace.entries;
    }
    if (entries.empty()) return 0;
    const int file = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (file < 0) return -1;
    std::string text = "# order of first call: calls, frame of the first call, function\n";
    for (const Entry& entry : entries) {
        text += std::to_string(entry.calls) + " " + std::to_string(entry.first_at_frame) + " " + NameOf(entry.function) + "\n";
    }
    size_t done = 0;
    while (done < text.size()) {
        const ssize_t wrote = write(file, text.data() + done, text.size() - done);
        if (wrote <= 0) break;
        done += static_cast<size_t>(wrote);
    }
    close(file);
    return static_cast<int>(entries.size());
}

}  // extern "C"

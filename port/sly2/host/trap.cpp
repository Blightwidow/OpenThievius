// SPDX-License-Identifier: AGPL-3.0-or-later
// What a function without host code does when it is called (trap.h).

#include "trap.h"

// A program that does not link the call trace (the small test programs) has no dump to write: this empty one is weak and call_trace.cpp's replaces it.
extern "C" __attribute__((weak)) int sly2_host_call_trace_dump(const char*) { return 0; }

#include <execinfo.h>
#include <signal.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include <mutex>
#include <set>
#include <string>

namespace {
Sly2HostTrapHandler g_handler = nullptr;

// The crash boundary. A program that dies of a fatal signal (an abort from a trap, a bad pointer, a bad instruction) makes macOS show its
// "quit unexpectedly" dialog, and every test run that finds a bug would put one on screen. The signals are caught instead: the program says
// which, shows where (the top 32 frames) and leaves with the shell's status for it (128 + the signal), no dialog and no crash report. SLY2_HOST_CRASH_REPORT=1 leaves the
// signals alone (a debugger or a core file wants them).
void CrashBoundary(int signal_number, siginfo_t* info, void*) {
    const char prefix[] = "sly2: the program died of signal ";
    char digits[12];
    int length = 0;
    for (int value = signal_number; value > 0 && length < 10; value /= 10) digits[length++] = static_cast<char>('0' + value % 10);
    ssize_t ignored = write(2, prefix, sizeof prefix - 1);
    for (int index = length - 1; index >= 0; index--) ignored = write(2, &digits[index], 1);
    ignored = write(2, "\n", 1);
    if (info != nullptr) {  // the address the access faulted on, in hex
        char address[2 + 16 + 1] = "at 0x";
        const unsigned long long value = reinterpret_cast<unsigned long long>(info->si_addr);
        int count = 5;
        for (int shift = 60; shift >= 0; shift -= 4) address[count++] = "0123456789abcdef"[(value >> shift) & 0xF];
        address[count++] = '\n';
        ignored = write(2, address, static_cast<size_t>(count));
    }
    (void)ignored;
    void* frames[32];
    backtrace_symbols_fd(frames, backtrace(frames, 32), 2);  // where it happened (not strictly signal-safe, and the program is leaving anyway)
    // A run built with SLY2_TRACE_CALLS that names a file in SLY2_CALLS_ON_CRASH leaves the functions it had called there, as --calls does
    // at a normal end (the order of the first call, with the frame; not signal-safe either).
    if (const char* path = getenv("SLY2_CALLS_ON_CRASH")) {
        sly2_host_call_trace_dump(path);
    }
    _exit(128 + signal_number);
}

__attribute__((constructor)) void InstallCrashBoundary() {
    if (std::getenv("SLY2_HOST_CRASH_REPORT") != nullptr) return;
    struct sigaction action;
    std::memset(&action, 0, sizeof action);
    action.sa_sigaction = CrashBoundary;
    action.sa_flags = SA_SIGINFO;
    sigemptyset(&action.sa_mask);
    for (int signal_number : {SIGABRT, SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGTRAP}) sigaction(signal_number, &action, nullptr);
}
}

extern "C" {

void sly2_host_set_trap_handler(Sly2HostTrapHandler handler) { g_handler = handler; }

void sly2_host_trap(const char* name) {
    // SLY2_HOST_TRAP_CONTINUE=1 (an experiment, not the game's behaviour): say which function was called, once, and go on as if it returned
    // nothing, to list the missing functions a run meets instead of stopping at the first.
    if (std::getenv("SLY2_HOST_TRAP_CONTINUE") != nullptr) {
        static std::mutex mutex;
        static std::set<std::string> reported;
        std::lock_guard<std::mutex> lock(mutex);
        if (reported.insert(name != nullptr ? name : "(unnamed)").second) {
            std::fprintf(stderr, "sly2: missing function %s\n", name != nullptr ? name : "(unnamed)");
            std::fflush(stderr);
        }
        return;
    }
    std::fprintf(stderr, "sly2: called a function that has no host code: %s\n", name != nullptr ? name : "(unnamed)");
    std::fflush(stderr);
    if (g_handler != nullptr) {
        g_handler(name);
    }
    std::abort();
}

void sly2_host_narrow_trap(const void* pointer) {
    std::fprintf(stderr, "sly2: a host pointer %p was cast to a 32-bit int (its address is wider than the console's)\n", pointer);
    std::fflush(stderr);
    if (g_handler != nullptr) {
        g_handler("pointer narrowed to 32 bits");
    }
    std::abort();
}

}  // extern "C"

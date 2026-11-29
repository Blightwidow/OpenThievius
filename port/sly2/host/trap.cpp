// SPDX-License-Identifier: AGPL-3.0-or-later
// What a function without host code does when it is called (trap.h).

#include "trap.h"

#include <cstdio>
#include <cstdlib>

namespace {
Sly2HostTrapHandler g_handler = nullptr;
}

extern "C" {

void sly2_host_set_trap_handler(Sly2HostTrapHandler handler) { g_handler = handler; }

void sly2_host_trap(const char* name) {
    std::fprintf(stderr, "sly2: called a function that has no host code: %s\n", name != nullptr ? name : "(unnamed)");
    std::fflush(stderr);
    if (g_handler != nullptr) {
        g_handler(name);
    }
    std::abort();
}

}  // extern "C"

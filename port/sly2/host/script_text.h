// SPDX-License-Identifier: AGPL-3.0-or-later
// The level's own scripts as text, to read what a task waits for or what an object does on an event. SLY2_TRACE_SCRIPTS=1 prints every entry
// of a level's script blocks as it loads, and which object runs which. The text is the disc's data: read it, never commit it.
#pragma once

#include <string>

struct CPair;

namespace sly2::host {

// An expression and its operands in brackets; calls of built-in functions by the function's name, options by number and the function they reach.
std::string script_text(const CPair *pair, int depth = 0);

}  // namespace sly2::host

extern "C" {
void sly2_host_trace_script(int block, int entry, const CPair *pair);
void sly2_host_trace_script_owner(int block, int entry, int object, int object_class);
}

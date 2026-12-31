// SPDX-License-Identifier: AGPL-3.0-or-later
// What a script needs to know of the running game (input_script.h): where the player is, and the changes that take it to a place. Everything
// here reads or changes the game's own objects, so call it on the game's thread; a read of the controller is one.
#pragma once

#include <array>
#include <string>

#include "input_script.h"

namespace sly2::host {

Situation play_situation();
bool play_task_opened(int task);
// Where an object of the world is, or the nearest guard for InputScript::kNearestGuard; false when there is none.
bool play_find(int object, float& x, float& y);
void play_change(const std::string& name, const std::array<float, 3>& numbers);

// SLY2_TRACE_PLAY=1: once a second, prints the level, the player's place and the current job and task; and every change of a task's state
// or of the record a running sequence waits at. With SLY2_TRACE_SCRIPTS=1 (script_text.h) also every sequence's records, once for each level.
void play_trace(unsigned long long read);

}  // namespace sly2::host

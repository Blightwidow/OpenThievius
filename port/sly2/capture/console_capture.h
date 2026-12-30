// SPDX-License-Identifier: AGPL-3.0-or-later
// Captures of the original game: see console_capture.cpp.
#pragma once

// Whether the tool asks for a capture.
bool capture_wanted();

// Runs one, on the emulator's processor thread, with the disc in and the machine paused. Returns the program's exit status.
int run_capture();

// For the main thread, until the other says that it is done: macOS hands some of the work for the picture to it.
void wait_for_capture();
void capture_finished();

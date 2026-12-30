// SPDX-License-Identifier: AGPL-3.0-or-later
// The rows the port adds to the game's Options page, beside the game's own (src/smartguard-ac): so far the left and right of the camera.
#ifndef SLY2_HOST_OPTIONS_MENU_H
#define SLY2_HOST_OPTIONS_MENU_H
#include "pausemenu.h"

// The kinds of the port's items: past every text number of the disc, since the game takes an item's kind for its text.
enum HostOptionKind { HOSTOPTION_CameraNormal = 0x10000, HOSTOPTION_CameraReversed };

// The functions the game's units call are declared at the end of pausemenu.h (port/sly2/edits/include@pausemenu.h.edit).
#endif

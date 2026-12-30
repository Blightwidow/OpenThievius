// SPDX-License-Identifier: AGPL-3.0-or-later
// What the game says about its saves. The disc's own messages speak of a memory card in a slot; here the saves are files in a folder.
#ifndef SLY2_HOST_SAVE_MESSAGES_H
#define SLY2_HOST_SAVE_MESSAGES_H

#ifdef __cplusplus
extern "C" {
#endif

// The message of a state of the game's card menu, or null when the disc's own is right.
const char *sly2_host_save_message(int state);

#ifdef __cplusplus
}
#endif

#endif

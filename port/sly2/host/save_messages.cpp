// SPDX-License-Identifier: AGPL-3.0-or-later
#include "save_messages.h"

// The states are the ones of src/memcard-memory/memcard_memory_1accc8.cpp (CARD_PROMPT_*).
const char* sly2_host_save_message(int state) {
    switch (state) {
    case 17:
    case 36:
    case 46: return "The folder of your saved games cannot be used.\n\nYou can go on playing, but your progress will not be saved.";
    case 20:
    case 23: return "Your saved games could not be created.\n\nCheck that the disk is not full and that its folder can be written to.";
    case 22: return "Preparing your saved games...";
    case 24: return "There is no room left for your saved games.";
    case 26: return "Saving...";
    case 29: return "The game could not be saved.\n\nYour previous save has been kept.";
    case 34: return "Your progress is saved automatically as you play.\n\nDo not close the game while it says that it is saving.";
    case 35: return "The game could not be saved automatically.\n\nYour previous save has been kept.";
    default: return nullptr;
    }
}

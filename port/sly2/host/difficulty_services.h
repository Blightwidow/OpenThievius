/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The difficulty record's event handler on a host (difficulty_services.cpp): replaces the decompilation's draft of OnDifficultyEvent (an m2c dump
   written for retail's 4-byte pointers). */
#ifndef SLY2_HOST_DIFFICULTY_SERVICES_H
#define SLY2_HOST_DIFFICULTY_SERVICES_H

struct DIFFICULTY;

extern "C" {
void OnDifficultyEvent(struct DIFFICULTY *difficulty, int event, void *argument);
}

#endif

// SPDX-License-Identifier: AGPL-3.0-or-later
// How long the game's clock takes a frame to be (MarkClockTick, new_14cdb0/InitClock_file.cpp).
//
// The game counts a sixtieth of a second for a frame at least and two at most. On the console a frame begins at a television's vertical blank, so none
// is shorter. On a host the start of a frame moves by some milliseconds: a frame that begins late makes the next one short. Counted as whole ones, the
// short frames put the clock 8 % ahead of real time, and of the sound. What a short frame was given too much is taken from the longer ones after it.
#ifndef SLY2_HOST_FRAME_CLOCK_H
#define SLY2_HOST_FRAME_CLOCK_H

// `ahead` keeps the seconds that the clock is ahead; it starts at 0.
inline float sly2_host_frame_seconds(float elapsed, float shortest, float longest, float *ahead) {
    if (elapsed < shortest) {
        *ahead += shortest - elapsed;
        if (*ahead > longest) *ahead = longest;  // the game runs faster than its frames for good: nothing to give back
        return shortest;
    }
    if (elapsed > longest) elapsed = longest;
    const float surplus = elapsed - shortest;
    const float back = *ahead < surplus ? *ahead : surplus;
    *ahead -= back;
    return elapsed - back;
}

#endif

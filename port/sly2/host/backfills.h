/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of assembly functions of Sly 2's game and SDK code that touch the EE's hardware, where the matched C
   cannot stand in. They depend on the decompilation's data (the game clock) or on hardware a host does not have, and
   are port-only: they are not the decompilation and retire when an equivalent function is decompiled. C and C++. */
#ifndef SLY2_HOST_BACKFILLS_H
#define SLY2_HOST_BACKFILLS_H

#ifdef __cplusplus
extern "C" {
#endif

/* The game clock's start-up (0x14CFE0, in the whole file of InitClock). Retail reads the CPU's cycle counter into the
   clock at +0x50, reads it again through TickReadCount into +0x48 (the tick count MarkClockTick differences), sets the
   nine rate factors at +0x18, `rateCopy` at +0xC and `rate` at +0x8 to 1.0, and calls InitClock. The host reads the
   counter through TickReadCount. The two tick fields are written at retail's offsets because the decompilation's
   CLOCK type does not hold them yet (MarkClockTick reads +0x48 the same way), so the clock object must be at least
   0x58 bytes. */
void StaticInitClock(void);

/* The IOP's start-up (0x1A7630, the third step of the game's start-up table, still assembly in the decompilation; its near-miss draft
   resets the IOP, loads the IOP modules of the SDK by SIF DMA and waits for them). The sound, pad, memory card and CD libraries
   answer natively on a host and nothing runs on an IOP, so there is nothing to reset or load. */
void func_001A7630(void);

/* The difficulty object's event handler (OnDifficultyEvent, 0x154A90: a near miss of score 45 in nonmatching/, raw m2c output that keeps
   its pointers in 32-bit fields, which cannot run on a host). On the event that creates the object it makes three save paths
   (suck_history, mission_0 to 2), on the save event it writes the difficulty to them and on a mission event it adds to the suck
   count. The host handles none of them: the object has no save paths and the difficulty is not saved. A stand-in so the game's loop
   can go on; it retires when the function is matched. */
void OnDifficultyEvent(void *object, int event, void *argument);

/* Handlers of hardware nothing raises on a host: the VIF1 DMA interrupt (cause 5: it clears the VIF1 stall and
   returns -1, so no later handler runs), the MPEG output queue's write into the IPU's DMA channel, and the SIF command
   callback. The renderer, a host MPEG decoder and the IOP replacement stand in for them, so they do nothing. */
int Vif1InterruptHandler(int cause);
void CbWrite__15CQueueOutputIpuiPv(void *queue, unsigned size, void *source);
void func_00242E48(void *command);

#ifdef __cplusplus
}
#endif
#endif

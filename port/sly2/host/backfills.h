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

/* Handlers of hardware nothing raises on a host: the VIF1 DMA interrupt (cause 5: it clears the VIF1 stall and
   returns -1, so no later handler runs), the MPEG output queue's write into the IPU's DMA channel, and the SIF command
   callback. The renderer, a host MPEG decoder and the IOP replacement stand in for them, so they do nothing. */
int Vif1InterruptHandler(int cause);
void CbWrite__15CQueueOutputIpuiPv(void *queue, unsigned size, void *source);
void func_00242E48(void *command);

/* Entries of the constructor list (constructor_list.cpp) whose source file the staging leaves out (it carries assembly of its own), so
   no host code exists for the file's static initialiser. Each does nothing here:
   - StaticInitializeSidebagSlotheaps_thunk only creates the six counted slot heaps, which the first entry to run creates
     already (a later entry only counts);
   - func_0015CD48 (the explosion file's) and InitStaticBitmapB_thunk (the palette file's) also build static records and a 256-entry
     palette that the emitters and the bitmap code read later; those stay zero until their file is staged. */
void StaticInitializeSidebagSlotheaps_thunk(void);
void func_0015CD48(void);
void InitStaticBitmapB_thunk(void);

#ifdef __cplusplus
}
#endif
#endif

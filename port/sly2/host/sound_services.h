/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host version of Sly 2's sound library client (989snd, src/sdk/snd_*), which on the console sends commands to the sound
   module on the IOP over a SIF RPC and reads their results back from buffers the IOP writes by DMA. Its batching and its
   return buffers live in data the decompilation types as 32-bit words, so the host replaces the transport and keeps the
   game's own thin wrappers (snd_PlaySoundVolPanPMPB, snd_SetMasterVolume, ...), which only pack their arguments into a
   command: staging leaves the transport units out (port/tools/stage_sly2.py) and this file defines their symbols.

   Every command is executed at once. What it plays is up to a player (sly2_host_sound_set_player; the program connects sound_mixer.h):
   it gets every command and gives the handles of banks, streams and sounds. Without a player the module makes no sound: a
   sound or a stream does not start (0), a sound has already finished when it is asked about (snd_SoundIsStillPlaying_CB
   reports 0, so nothing in the game waits for a line that nobody hears), and a bank load gives a new nonzero bank number (0
   means it failed). The master volume reads back what was set (0x400 at the start). A command with a callback has it called,
   with the command's result, by the next snd_FlushSoundCommands, as the game's update loop expects. An observer sees every
   command and its result, and SLY2_TRACE_SOUND=1 prints them. C and C++. */
#ifndef SLY2_HOST_SOUND_SERVICES_H
#define SLY2_HOST_SOUND_SERVICES_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* the port's controls */
typedef void (*Sly2SoundObserver)(void *context, int command, const void *payload, int size, int result);
void sly2_host_sound_set_observer(Sly2SoundObserver observer, void *context);
typedef int (*Sly2SoundPlayer)(void *context, int command, const void *payload, int size);
void sly2_host_sound_set_player(Sly2SoundPlayer player, void *context);
void sly2_host_sound_reset(void); /* as before snd_StartSoundSystem: no banks, no sounds, no callbacks pending */
unsigned sly2_host_sound_flags(void);       /* what snd_StartSoundSystem was given */
int sly2_host_sound_master_volume(int group);
int sly2_host_sound_playback_mode(void);
int sly2_host_sound_sounds_started(void);
int sly2_host_sound_banks_loaded(void);     /* loaded and not unloaded */
int sly2_host_sound_commands(void);         /* sent since the last reset */
int sly2_host_sound_callbacks_pending(void);

/* the transport the game's wrappers call */
void snd_StartSoundSystem(unsigned flags);
int snd_FlushSoundCommands(void);           /* 1 while callbacks were waiting, 0 once none is */
int snd_GotReturns__Fv(void);               /* 1: every command has its result */
void snd_PostMessage__Fv(void);
int snd_BankLoadByLoc(int location, int second);
int snd_SendIOPCommandAndWait(int command, int size, void *payload);                     /* a command that waits for its result */
int snd_SendIOPCommandNoWait__FiiPcPFiUl_vUl(int command, int size, char *data, void (*callback)(int, uint64_t), uint64_t argument);
int snd_StreamSafeCdSync(int mode);         /* the CD library's sync: the sound module streams nothing here */

#ifdef __cplusplus
}
#endif
#endif

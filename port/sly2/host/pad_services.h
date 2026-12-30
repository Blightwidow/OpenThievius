/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of Sly 2's pad library calls, replacing the SDK's pad client (which binds IOP servers, sends requests
   through SIF RPC and reads frames the IOP writes) at the API the game calls. One DualShock 2 is present at port 0 slot 0,
   in analog mode, with two actuators and pressure mode; the game's own negotiation (src/joy/InitJoy_file.cpp, UpdateJoy) is
   what fixes the values it gets back. Requests complete at once, so scePadGetState reads 0 after any of them.

   The buttons come from a source the platform installs (sly2_host_set_pad_source; pad_source.h adapts the port's
   openrac::platform::Pad), and the rumble the game sets goes back to it. C and C++. */
#ifndef SLY2_HOST_PAD_SERVICES_H
#define SLY2_HOST_PAD_SERVICES_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Where the pad's state comes from. `read` fills the 32-byte libpad read buffer (+0 status, +1 mode, +2 and +3 buttons high
   byte first and active low, +4..+7 the sticks, +8..+19 pressure) and returns 1 when a pad is present; `rumble` receives
   the small motor (on or off) and the large motor's speed. `present` says whether a pad is there without reading it: the game asks
   several times for each read, and a source may count its reads. Any may be null; `read` answers for `present` then. */
typedef struct Sly2HostPadSource {
    int (*read)(void *user, int port, int slot, uint8_t buffer[32]);
    void (*rumble)(void *user, int port, int slot, int small_motor, int large_motor);
    void *user;
    int (*present)(void *user, int port, int slot);
} Sly2HostPadSource;

void sly2_host_set_pad_source(const Sly2HostPadSource *source);

int scePadInit(int mode);                              /* 1 */
int scePadPortOpen(int port, int slot, void *buffer);  /* 1 for port 0 slot 0, the buffer is the IOP's and unused */
int scePadGetState(int port, int slot);                /* the state of the last request: 0, it is done; 0 when not open */
int func_00243388(int port, int slot);                 /* the pad's state: 6 stable, 0 none, 0x63 not open (the SDK's own name for it is not known) */
int scePadRead(int port, int slot, void *destination); /* the number of bytes written (32), 0 for none */
int scePadInfoMode(int port, int slot, int term, int index);
int scePadSetMainMode(int port, int slot, int mode, int lock);
int scePadInfoAct(int port, int slot, int actuator, int term);
int scePadSetActAlign(int port, int slot, uint8_t *data);
int scePadInfoPressMode(int port, int slot);
int scePadEnterPressMode(int port, int slot);
int scePadSetActDirect(int port, int slot, uint8_t *data); /* six bytes: small motor on or off, large motor speed, then four unused */

#ifdef __cplusplus
}
#endif
#endif

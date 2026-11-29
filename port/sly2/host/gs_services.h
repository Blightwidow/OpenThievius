/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of the SDK's GS path calls (assembly in retail: they poll the GIF channel and the GIF's own registers). The paths
   here are the GIF DMA channel of the register model (mmio.h): sceGsResetPath has nothing to reset, and sceGsSyncPath waits for the
   channel's transfer to finish (the device thread clears STR) and returns 0, or -1 when `timeout` polls (1 ms each, 0 for no
   limit) pass first. A mode other than 0 only asks whether the path is idle: 0 when it is, -1 when it is not. C and C++. */
#ifndef SLY2_HOST_GS_SERVICES_H
#define SLY2_HOST_GS_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

void sceGsResetPath(void);
int sceGsSyncPath(int mode, int timeout);

#ifdef __cplusplus
}
#endif
#endif

/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The set-up of a world window target on a host (window_services.cpp): replaces the decompilation's draft of func_001BE398 (a near miss with a
   wrong DMAS_DetachCopyPermanent call and a pointer in a 4-byte field). */
#ifndef SLY2_HOST_WINDOW_SERVICES_H
#define SLY2_HOST_WINDOW_SERVICES_H

struct ROGWINDOW;
struct ZPR;

extern "C" {
void func_001BE398(struct ROGWINDOW *window, struct ZPR *pool);
}

#endif

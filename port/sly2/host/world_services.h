/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The world's object search on a host (world_services.cpp). C and C++. */
#ifndef SLY2_HOST_WORLD_SERVICES_H
#define SLY2_HOST_WORLD_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

struct LO;

/* The objects of a class and its subclasses (0x15E9C8: the decompilation has only a draft, written for retail's 32-bit layout). `kind` is the
   low byte of `flags`: only kind 5 (every object of the world, walked per class id) is written; bit 0x100 keeps the objects whose grfo
   bit 60 is set and 0x200 keeps counting past `max`. Returns how many objects match (at most `max` unless 0x200). Any other kind stops
   the run with a message, as an unsupported service does. */
int CploFindSwObjectsByClass(void *world, unsigned flags, int cid, void *owner, int max, struct LO **found);

#ifdef __cplusplus
}
#endif

#endif

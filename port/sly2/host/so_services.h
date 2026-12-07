/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of SO functions whose decompiled C reads a retail-layout view of the object (so_services.cpp). */
#ifndef SLY2_HOST_SO_SERVICES_H
#define SLY2_HOST_SO_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

struct SO;

/* the object's physics-and-collision block, allocated through its virtual PoxaAlloc on the root of its group the first time one is needed */
void EnsureSoOxa(struct SO *object);

#ifdef __cplusplus
}
#endif
#endif

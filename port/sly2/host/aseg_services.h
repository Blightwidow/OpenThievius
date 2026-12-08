/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of ASEG (animation) functions whose decompiled C reads a retail-layout view of the object (aseg_services.cpp). */
#ifndef SLY2_HOST_ASEG_SERVICES_H
#define SLY2_HOST_ASEG_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

struct ASEG;

/* an animation's record in a level: duration, channels (each with a curve object or a strip object), parts (each with an object), three event lists and
   the object's options */
void CAseg_LoadFromBrx(struct ASEG *aseg, void *stream);

#ifdef __cplusplus
}
#endif
#endif

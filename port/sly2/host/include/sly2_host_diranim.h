/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* A guard's direction animation at a host's sizes (STEPGUARD::diranim, what a kind-3 ANIMREF plays). The decompilation describes the object with a private
   struct in each source that touches it, all at retail's offsets; the staged sources share this one. It is a BASIC, so its vtable and its three pointers
   come first and are twice as wide here. */
#ifndef SLY2_HOST_DIRANIM_H
#define SLY2_HOST_DIRANIM_H
#include "lo.h"

struct ALO;
struct ASEG;
struct ASEGA;

/* one of the four animations of a set, with the way it moves and how fast */
struct DIRCHOICE {
    ASEG *paseg;
    QW direction;
    float word;
};

struct DIRANIM : BASIC {
    QW direction;        /* the velocity asked for */
    ALO *proot;          /* who plays it */
    ASEGA *phandle;      /* the animation playing */
    DIRCHOICE *achoice;  /* the set */
    DIRCHOICE *pchoice;  /* the entry playing */
    u32 grfapl;
    int fPrimary;        /* events 0x17D and 0x17E set and clear it */
    int fSecondary;      /* events 0x17F and 0x180 */
};

/* STEPGUARD keeps the object as bytes */
#define SLY2_DIRANIM_BYTES 0x80
typedef char sly2_host_diranim_fits[sizeof(DIRANIM) <= SLY2_DIRANIM_BYTES ? 1 : -1];
#endif

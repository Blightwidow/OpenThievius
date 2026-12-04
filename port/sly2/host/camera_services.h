/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The camera manager's policy stack on a host (camera_services.cpp). The build leaves out the decompilation's draft of SetCmPolicy because the
   name is declared here (port/tools/sly2_host_build.py); the definition has the C++ signature the callers use, with the game's own types
   (cm.h), so this header only names it. */
#ifndef SLY2_HOST_CAMERA_SERVICES_H
#define SLY2_HOST_CAMERA_SERVICES_H

struct CM;
struct CPLCY;
struct SO;

/* Push a camera policy onto the manager's priority-ordered stack (0x14E328); the first record is the current one. */
void SetCmPolicy(struct CM *pcm, int priority, struct CPLCY *pcplcy, struct SO *psoFocus, void *pv);

/* The camera manager's constructor on the C++ view of CM (0x14D3D8): the C callers pass the object as a pointer, the C++ ones as CM (an alias). */
extern "C" {
void *CM_Construct(void *pcm);
}

#endif

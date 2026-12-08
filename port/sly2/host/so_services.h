/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of SO functions whose decompiled C reads a retail-layout view of the object (so_services.cpp). */
#ifndef SLY2_HOST_SO_SERVICES_H
#define SLY2_HOST_SO_SERVICES_H

#ifdef __cplusplus
class CPloSink;
extern "C" {
#endif

struct SO;
struct ALO;
struct LO;
struct SW;

/* the object's physics-and-collision block, allocated through its virtual PoxaAlloc on the root of its group the first time one is needed */
void EnsureSoOxa(struct SO *object);

/* an animated object's transform for a reference id: the shared lookup, given the object's parent (the C source reads a retail-layout view of ALO) */
void *PxfFromAloRef(struct ALO *object, int id);

/* an animated object's transform for a reference id with no object context (the ALO slot that LoadXfmBaseFromBrx calls; the C source reads a
   retail-layout view of ALO) */
void FUN_0012a860(struct ALO *object, int id);

/* the loader of one clone set's entry in a level's object list (LoadSwObjectsFromBrx calls it): a prototype object that is created and given its options,
   or an instance of an earlier set, which is cloned, patched with option records, and given the objects loaded after it. The decompiled draft reads the world,
   the clone set and the object through retail's offsets. The sink takes what is made (objects for a new prototype, the clones then the loaded objects). */
void func_001C9B08(struct SW *world, struct LO *parent, int cid, int oid, int isplice, void *stream, class CPloSink *sink);

/* an object's clone id: the object's clone path becomes its old path's ids (up to the first -1) plus the new id, the path nodes it owned are released
   and the ones of a one-object set it can now own are claimed; with flag set, each of its children is given the id too */
void LO_SetCloneId(struct LO *object, int cloneId, int flag);

#ifdef __cplusplus
}
#endif
#endif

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
struct XF;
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
void LoadCloneObjectFromBrx(struct SW *world, struct LO *parent, int cid, int oid, int isplice, void *stream, class CPloSink *sink);

/* a solid object's clone (CloneAloHierarchy calls it): the copy of the template gets its own transforms, acts, collision shapes and physics block, and the
   pointers it kept into the template are moved into it. The decompiled draft reads the object through retail's layout. */
void CSo_Clone(struct SO *object, struct SO *base);
/* the group of segments a transform of kind 16 belongs to, copied for a clone of the object when the transform is the group's first
   (segment_services.cpp, which has their layout) */
void sly2_host_clone_segments(struct SO *object, struct SO *base, struct XF *transform);

/* SO slot 52 (relocate a transform pointer from a template to its clone); a pointer that is none of the two objects' transforms is left alone */
void RemapSoXfRef(struct SO *object, struct SO *source, struct XF **reference);

/* a world contact record's teardown (RemoveSoGeomFromOxa calls it when the object's last geometry leaves): the pairs it is in are unbound and freed, it leaves
   the world's lists and its bounds leave the three axis lists */
struct OXA;
void FreeSwPoxa(struct SW *world, struct OXA *record);

/* a state machine's load (CSm_LoadFromBrx): the loaded objects leave the world, then the states, the transitions and, per mask the transitions
   use, the table of distances between states */
struct SM;
void CSm_LoadFromBrx(struct SM *machine, void *stream);

/* a curve's measure (MeasureCrv): the arc length at each control point goes to `as`, from the curve's world matrix (cached beside it); a curve of
   Bezier segments is measured by sampling each segment (FillCrvcCache) */
struct CRV;
void MeasureCrv(struct CRV *curve);
void FillCrvcCache(struct CRV *curve, int segment);

/* a transform's rate matrix (GetXfLocalRateMatrix) and its change of kind (SetXfKind): the draft reads the transform through retail's offsets */
struct XF;
struct ALO;
struct MATRIX4;
void GetXfLocalRateMatrix(struct MATRIX4 *rate, struct XF *transform);
void SetXfKind(struct ALO *object, struct XF *transform, int kind);

/* a constraint's axis (ConstrFromCnstr): `cnstr` picks a lock kind and a local axis; the transform's rotation takes the axis into the world, normalised
   (a short one gives the zero vector), and the kind's lock count goes four bytes after... at `output` + 0x10 (PHYS::ctForce / ctTorque) */
void ConstrFromCnstr(struct SO *object, struct XF *transform, int cnstr, void *output);

/* an object's clone id: the object's clone path becomes its old path's ids (up to the first -1) plus the new id, the path nodes it owned are released
   and the ones of a one-object set it can now own are claimed; with flag set, each of its children is given the id too */
void LO_SetCloneId(struct LO *object, int cloneId, int flag);

#ifdef __cplusplus
}
#endif
#endif

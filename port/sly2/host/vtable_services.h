/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Retail vtables for a host's virtual calls (vtable_services.cpp). */
#ifndef SLY2_HOST_VTABLE_SERVICES_H
#define SLY2_HOST_VTABLE_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

/* Store in the object's vptr a host vtable made from the game's table of {delta, function} pairs (the same table gives the same vtable). */
void sly2_host_set_vptr(void *object, void *const *retail);

/* The same for a table of `words` entries: all its slots. */
void sly2_host_set_vptr_sized(void *object, void *const *retail, int words);

/* A class factory's new object, zeroed. */
void *sly2_host_object(void *object, unsigned size);

#ifdef __cplusplus
}
#endif
#endif

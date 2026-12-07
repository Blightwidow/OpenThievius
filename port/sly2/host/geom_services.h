/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of the collision-mesh functions that are VU0 code in retail (geom_services.cpp). */
#ifndef SLY2_HOST_GEOM_SERVICES_H
#define SLY2_HOST_GEOM_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

/* each of count points moved by the matrix (a row vector times the 4x4, translation in row 3): source to dest */
void TransformPoints(void *matrix, int count, void *source, void *dest);

/* the mesh `source` moved by the world matrix into `dest` (vertices, then each plane's normal and distance); a mesh that shares its vertices is left */
void TransformGeom(void *matrix, void *source, void *dest);

#ifdef __cplusplus
}
#endif
#endif

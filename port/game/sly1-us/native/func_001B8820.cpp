// SPDX-License-Identifier: AGPL-3.0-or-later
// Transform collider mesh data into its preallocated world-space buffers.
#include "sly1/host_abi.h"

struct Mesh03Host {
    f32 radius;
    s32 vertex_count;
    void* vertices;
    s32 face_count;
    void* faces;
    s32 edge_count;
    void* edges;
    void* points;
    void* words;
};

struct Face03Host {
    f32 normal[4];
    f32 offset;
    void* first;
    void* edges;
    u16 padding;
    u16 vertex;
};

typedef u64 QuadB8820 __attribute__((mode(TI)));

static void transform_mesh_vector(const f32* rotation, const f32* position,
                                  const f32* input, f32* output, bool translate) {
    f32 v[4];
    __builtin_memcpy(v, input, sizeof(v));
    f32 result[4];
    for (s32 i = 0; i < 3; ++i) {
        result[i] = rotation[i] * v[0] + rotation[4 + i] * v[1] +
                    rotation[8 + i] * v[2] + (translate ? position[i] : 0.0f);
    }
    result[3] = translate ? 1.0f : 0.0f;
    __builtin_memcpy(output, result, sizeof(result));
}

extern "C" void func_001B8820(const Mesh03Host* source, Mesh03Host* destination,
                              QuadB8820 position, const void* rotation_matrix) {
    if (!source || !destination || !rotation_matrix) return;
    // The retail mesh copy can share stationary source vertices.
    if (source->vertices == destination->vertices) return;
    f32 translation[4];
    __builtin_memcpy(translation, &position, sizeof(translation));
    const f32* rotation = static_cast<const f32*>(rotation_matrix);
    const f32* vertices = static_cast<const f32*>(source->vertices);
    f32* world_vertices = static_cast<f32*>(destination->vertices);
    const Face03Host* faces = static_cast<const Face03Host*>(source->faces);
    Face03Host* world_faces = static_cast<Face03Host*>(destination->faces);

    if (vertices && world_vertices) {
        for (s32 i = 0; i < source->vertex_count; ++i)
            transform_mesh_vector(rotation, translation, vertices + 4 * i,
                                  world_vertices + 4 * i, true);
    }
    if (faces && world_faces) {
        for (s32 i = 0; i < source->face_count; ++i) {
            if (faces != world_faces) __builtin_memcpy(&world_faces[i], &faces[i], sizeof(Face03Host));
            transform_mesh_vector(rotation, translation, faces[i].normal, world_faces[i].normal, false);
            const u16 vertex = world_faces[i].vertex;
            if (world_vertices && vertex < source->vertex_count) {
                const f32* p = world_vertices + 4 * vertex;
                const f32* n = world_faces[i].normal;
                world_faces[i].offset = n[0] * p[0] + n[1] * p[1] + n[2] * p[2];
            }
        }
    }
    if (source->points && destination->points) {
        const f32* points = static_cast<const f32*>(source->points);
        f32* world_points = static_cast<f32*>(destination->points);
        for (s32 i = 0; i < source->face_count; ++i)
            transform_mesh_vector(rotation, translation, points + 4 * i, world_points + 4 * i, true);
    }
    if (source->words && destination->words && source->words != destination->words && source->face_count > 0)
        __builtin_memcpy(destination->words, source->words, source->face_count * sizeof(u32));
    destination->radius = source->radius;
    destination->vertex_count = source->vertex_count;
    destination->face_count = source->face_count;
    destination->edge_count = source->edge_count;
    destination->edges = source->edges;
}

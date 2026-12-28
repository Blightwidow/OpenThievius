// SPDX-License-Identifier: AGPL-3.0-or-later
#include "sly1/host_abi.h"
#include <cassert>
#include <cmath>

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
extern "C" void func_001B8820(const Mesh03Host*, Mesh03Host*, QuadB8820, const void*);

static bool near_value(f32 a, f32 b) { return std::fabs(a - b) < 0.0001f; }

int main() {
    static_assert(sizeof(Face03Host) == 32, "requires i386 layout");
    alignas(16) f32 vertices[4] = {2, 0, 0, 1};
    alignas(16) f32 world_vertices[4] = {};
    alignas(16) f32 points[4] = {0, 1, 0, 1};
    alignas(16) f32 world_points[4] = {};
    alignas(16) f32 rotation[12] = {0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1, 0};
    alignas(16) f32 translation[4] = {10, 20, 30, 0};
    Face03Host face = {{1, 0, 0, 0}, 0, nullptr, nullptr, 0, 0};
    Face03Host world_face = {};
    u32 word = 42, world_word = 0;
    Mesh03Host source = {5, 1, vertices, 1, &face, 0, nullptr, points, &word};
    Mesh03Host destination = {0, 0, world_vertices, 0, &world_face, 0, nullptr,
                              world_points, &world_word};
    QuadB8820 position;
    __builtin_memcpy(&position, translation, sizeof(position));
    Mesh03Host shared = destination;
    shared.vertices = source.vertices;
    func_001B8820(&source, &shared, position, rotation);
    assert(vertices[0] == 2 && vertices[1] == 0 && vertices[2] == 0);
    assert(world_face.offset == 0 && world_points[0] == 0 && world_word == 0);
    assert(shared.vertex_count == 0 && shared.face_count == 0);

    func_001B8820(&source, &destination, position, rotation);
    assert(near_value(world_vertices[0], 10) && near_value(world_vertices[1], 22));
    assert(near_value(world_vertices[2], 30) && near_value(world_vertices[3], 1));
    assert(near_value(world_face.normal[0], 0) && near_value(world_face.normal[1], 1));
    assert(near_value(world_face.offset, 22));
    assert(near_value(world_points[0], 9) && near_value(world_points[1], 20));
    assert(world_word == 42 && destination.vertex_count == 1 && destination.face_count == 1);
}

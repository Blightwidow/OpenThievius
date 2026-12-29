# SPDX-License-Identifier: AGPL-3.0-or-later
"""The port's host versions of VU0 functions (port/sly2/host/vu0_services.cpp), checked by what the maths must satisfy: an inverse times the
matrix is the identity, a built basis is orthonormal, a conversion composes the way its cases say. Needs a sly2-decomp checkout (the file includes
the staged headers) and clang++."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / "port" / "sly2" / "host"
sys.path.insert(0, str(ROOT / "port" / "tools"))
import sly2  # noqa: E402
import stage_sly2  # noqa: E402

PROGRAM = r"""
#include "vu0_services.cpp"
#include "microprograms.h"
#include <initializer_list>
#include <stdio.h>
#include <math.h>
extern "C" int strcmp(const char*, const char*);

SW g_sw;
LM g_2bbb60;
extern "C" float GLimitLm__FP2LMf(LM*, float value) { return value; }
extern "C" void func_0022FA20(SO*) {}  // the game's C, outside this program
void ConvertHsvToRgb(VECTOR* hsv, VECTOR* rgb) { rgb->x = rgb->y = rgb->z = hsv->z; }

typedef float Matrix[12];  // three rows of four

static void multiply(const Matrix a, const Matrix b, Matrix out) {  // rows of a times b
    for (int row = 0; row < 3; ++row)
        for (int column = 0; column < 3; ++column)
            out[row * 4 + column] = a[row * 4] * b[column] + a[row * 4 + 1] * b[4 + column] + a[row * 4 + 2] * b[8 + column];
}

static float distance(const Matrix a, const Matrix b) {
    float worst = 0;
    for (int row = 0; row < 3; ++row)
        for (int column = 0; column < 3; ++column) worst = fmaxf(worst, fabsf(a[row * 4 + column] - b[row * 4 + column]));
    return worst;
}

static const Matrix kIdentity = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
static const Matrix kRotation = {0.36f, 0.48f, -0.8f, 0, -0.8f, 0.6f, 0, 0, 0.48f, 0.64f, 0.6f, 0};  // orthonormal rows
static const Matrix kScale = {2, 0, 0, 0, 0, 3, 0, 0, 0, 0, 4, 0};

struct XfPrefix { float before[16]; float world[16]; };

int main(int, char** arguments) {
    const char* name = arguments[1];
    if (!strcmp(name, "inverse")) {
        Matrix inverse, product;
        InvertMatrix3(inverse, kScale);
        multiply(kScale, inverse, product);
        printf("scale %.4f\n", distance(product, kIdentity));
        InvertMatrix3(inverse, kRotation);
        multiply(kRotation, inverse, product);
        printf("rotation %.4f\n", distance(product, kIdentity));
    } else if (!strcmp(name, "convert_none")) {
        Rows3 result;
        ConvertXfMat(&result, nullptr, nullptr, reinterpret_cast<const Rows3*>(kRotation));
        printf("%.4f\n", distance(reinterpret_cast<float*>(&result), kRotation));
    } else if (!strcmp(name, "convert_parent")) {  // a matrix of the parent's frame: the parent's inverse takes it back
        XfPrefix parent;
        __builtin_memset(&parent, 0, sizeof parent);
        __builtin_memcpy(parent.world, kRotation, sizeof(float) * 3 * 4);
        Matrix local, expected;
        InvertMatrix3(expected, kRotation);
        multiply(kScale, expected, local);  // kScale in the parent's inverse
        Rows3 result;
        ConvertXfMat(&result, nullptr, reinterpret_cast<const char*>(&parent), reinterpret_cast<const Rows3*>(kScale));
        printf("%.4f\n", distance(reinterpret_cast<float*>(&result), local));
    } else if (!strcmp(name, "convert_source")) {
        XfPrefix source;
        __builtin_memset(&source, 0, sizeof source);
        __builtin_memcpy(source.world, kRotation, sizeof(float) * 3 * 4);
        Matrix expected;
        multiply(kScale, kRotation, expected);
        Rows3 result;
        ConvertXfMat(&result, reinterpret_cast<const char*>(&source), nullptr, reinterpret_cast<const Rows3*>(kScale));
        printf("%.4f\n", distance(reinterpret_cast<float*>(&result), expected));
    } else if (!strcmp(name, "basis")) {
        const float direction[4] = {1, 2, 2, 0}, up[4] = {0, 0, 1, 0};
        Quad a, b;
        __builtin_memcpy(&a, direction, 16);
        __builtin_memcpy(&b, up, 16);
        Matrix basis;
        BuildOrthonormalMatrixY__FP6VECTORT0P7MATRIX3(basis, a, b);
        Matrix transposed = {basis[0], basis[4], basis[8], 0, basis[1], basis[5], basis[9], 0, basis[2], basis[6], basis[10], 0}, product;
        multiply(basis, transposed, product);
        printf("orthonormal %.4f first %.4f\n", distance(product, kIdentity), fabsf(basis[0] - 1.0f / 3.0f));
    } else if (!strcmp(name, "perpendicular")) {
        const float vector[4] = {3, -1, 2, 0};
        Quad quad;
        __builtin_memcpy(&quad, vector, 16);
        Quad result = GetPerpendicularVector(quad);
        float lanes[4];
        __builtin_memcpy(lanes, &result, 16);
        printf("dot %.4f length %.4f\n", fabsf(lanes[0] * 3 - lanes[1] + lanes[2] * 2), sqrtf(lanes[0] * lanes[0] + lanes[1] * lanes[1] + lanes[2] * lanes[2]));
    } else if (!strcmp(name, "graph")) {
        GraphVertex vertices[2];
        __builtin_memset(vertices, 0, sizeof vertices);
        GraphLink links[2][1];
        __builtin_memset(links, 0, sizeof links);
        vertices[0].position[0] = 3;
        vertices[1].position[1] = 4;
        vertices[0].linkCount = vertices[1].linkCount = 1;
        vertices[0].links = links[0];
        vertices[1].links = links[1];
        links[0][0].vertex = &vertices[1];
        links[1][0].vertex = &vertices[0];
        Graph graph = {2, vertices};
        HookupCg__FP2CG(&graph);
        printf("%.4f %.4f\n", links[0][0].distance, links[1][0].distance);
    } else if (!strcmp(name, "mul4")) {  // translations compose, row 3 of the left carries the translation through the right
        MATRIX4 left, right;
        __builtin_memset(&left, 0, sizeof left);
        __builtin_memset(&right, 0, sizeof right);
        for (int i = 0; i < 4; ++i) left.mat[i][i] = right.mat[i][i] = 1.0f;
        right.mat[0][0] = right.mat[1][1] = right.mat[2][2] = 2;
        left.mat[3][0] = 1; left.mat[3][1] = 2; left.mat[3][2] = 3;
        right.mat[3][0] = 4; right.mat[3][1] = 5; right.mat[3][2] = 6;
        MATRIX4 product = left * right, same = __ml__FRC7MATRIX4T0(left, right), pointers;
        __ml__FRC7MATRIX4T0(&pointers, &left, &right);
        printf("%.1f %.1f %.1f %.1f same %d pointers %d\n", product.mat[3][0], product.mat[3][1], product.mat[3][2], product.mat[3][3],
               !__builtin_memcmp(&product, &same, sizeof product), !__builtin_memcmp(&product, &pointers, sizeof product));
    } else if (!strcmp(name, "transposed")) {  // transpose(R) x R = identity for a rotation; transpose(R) x S has S's rows mixed by R's columns
        Matrix product;
        MatMulMatTransMat(product, kRotation, kRotation);
        printf("identity %.4f", distance(product, kIdentity));
        MatMulMatTransMat(product, kRotation, kScale);
        printf(" x %.4f y %.4f\n", fabsf(product[0] - 0.36f * 2), fabsf(product[5] - 0.6f * 3));
    } else if (!strcmp(name, "normalize")) {  // a rotation with rows scaled and bent comes back orthonormal and keeps its first row's direction
        Matrix matrix = {0.72f, 0.96f, -1.6f, 0, -0.8f, 0.7f, 0.1f, 0, 0.9f, 0.1f, 0.7f, 0};
        NormalizeRotateMatrix3__FP7MATRIX3(matrix);
        Matrix transposed = {matrix[0], matrix[4], matrix[8], 0, matrix[1], matrix[5], matrix[9], 0, matrix[2], matrix[6], matrix[10], 0}, product;
        multiply(matrix, transposed, product);
        printf("orthonormal %.4f first %.4f\n", distance(product, kIdentity), fabsf(matrix[0] - 0.36f) + fabsf(matrix[1] - 0.48f) + fabsf(matrix[2] + 0.8f));
        Matrix rotation;
        __builtin_memcpy(rotation, kRotation, sizeof rotation);
        for (int i = 0; i < 12; ++i) rotation[i] *= 3;
        NormalizeRotateMatrix3__FP7MATRIX3(rotation);
        printf("scaled %.4f\n", distance(rotation, kRotation));
    } else if (!strcmp(name, "bezier")) {
        const float p0[4] = {0, 0, 0, 1}, m0[4] = {1, 0, 0, 0}, p1[4] = {4, 2, 0, 1}, m1[4] = {0, 1, 0, 0};
        Quad a, b, c, d, position, velocity, acceleration;
        __builtin_memcpy(&a, p0, 16); __builtin_memcpy(&b, m0, 16); __builtin_memcpy(&c, p1, 16); __builtin_memcpy(&d, m1, 16);
        float lanes[4], speed[4];
        EvaluateBezierPos__FfffP6VECTORN63(2.0f, 0.0f, 1.0f, a, b, c, d, &position, &velocity, nullptr);
        __builtin_memcpy(lanes, &position, 16); __builtin_memcpy(speed, &velocity, 16);
        printf("start %.3f %.3f w %.1f velocity %.3f %.3f\n", lanes[0], lanes[1], lanes[3], speed[0], speed[1]);
        EvaluateBezierPos__FfffP6VECTORN63(2.0f, 2.0f, 1.0f, a, b, c, d, &position, &velocity, &acceleration);
        __builtin_memcpy(lanes, &position, 16); __builtin_memcpy(speed, &velocity, 16);
        printf("end %.3f %.3f velocity %.3f %.3f\n", lanes[0], lanes[1], speed[0], speed[1]);
        EvaluateBezierPos__FfffP6VECTORN63(2.0f, 1.0f, 1.0f, a, b, c, d, &position, nullptr, nullptr);
        __builtin_memcpy(lanes, &position, 16);
        printf("middle %.3f %.3f\n", lanes[0], lanes[1]);  // (p0 + p1) / 2 + T (m0 - m1) / 8
    }
    if (!strcmp(name, "ballistic")) {
        const float from[4] = {0, 0, 10, 0}, to[4] = {4, 6, 10, 0}, gravity[4] = {0, 0, -10, 0};
        Quad a, b, c;
        __builtin_memcpy(&a, from, 16); __builtin_memcpy(&b, to, 16); __builtin_memcpy(&c, gravity, 16);
        Quad velocity = VelBallistic(a, b, c, 2.0f);
        float lanes[4];
        __builtin_memcpy(lanes, &velocity, 16);  // back at the same height after 2 seconds of falling at 10
        printf("%.3f %.3f %.3f\n", lanes[0], lanes[1], lanes[2]);
    }
    if (!strcmp(name, "face_under_point")) {  // one line, x = 5: behind it face 1, inside the graph; in front of it face 2, outside
        CGF faces[3];
        CGE node = {1.0f, 0.0f, 5.0f, {CGE_LEAF | CGE_LEAF_INSIDE | 1, CGE_LEAF | 2}};
        CG graph = {};
        graph.acgf = faces;
        graph.ccge = 1;
        graph.acge = &node;
        const float left[4] = {4, 0, 0, 0}, right[4] = {6, 0, 0, 0};
        Quad behind, front;
        __builtin_memcpy(&behind, left, 16); __builtin_memcpy(&front, right, 16);
        printf("%d %d %d\n", (int)(PcgtPointInCgQuick(&graph, behind, 0) - faces), PcgtPointInCgQuick(&graph, front, 0) == nullptr,
               (int)(PcgtPointInCgQuick(&graph, front, CG_ALL_LEAVES) - faces));
    }
    if (!strcmp(name, "bounds")) {
        alignas(16) char storage[sizeof(SO)] = {};
        OXA record = {};
        SO* object = reinterpret_cast<SO*>(storage);
        object->poxa = &record;
        const float place[4] = {3, 4, 0, 0};
        Quad centre;
        __builtin_memcpy(&centre, place, 16);
        ExtendSoBounds(object, centre, 1.0f);
        printf("%.1f %.1f %.1f %.1f radius %.1f\n", record.aMin[0], record.aMin[2], record.aMax[0], record.aMax[1], record.sRadius);
    }
    if (!strcmp(name, "cull")) {
        const float planes[3][4] = {{1, -1, 0, 0}, {0, 0, 1, -1}, {0, 0, 0, 0}}, eye[4] = {0, 0, 0, 1};
        QW normals[3], camera, inside, faded, outside;
        for (int axis = 0; axis < 3; ++axis) __builtin_memcpy(&normals[axis], planes[axis], 16);
        const float in[4] = {0, 0, 5, 1}, far_[4] = {0, 0, 800, 1}, out[4] = {9, 0, 0, 1};  // planes x and y through the eye, a sphere of radius 2
        __builtin_memcpy(&camera, eye, 16); __builtin_memcpy(&inside, in, 16); __builtin_memcpy(&faded, far_, 16); __builtin_memcpy(&outside, out, 16);
        float seen[4];
        int count = 0;
        for (QW centre : {inside, faded, outside}) {
            StartCullOrdered(1.0f, 2.0f, centre, 1000.0f, normals[0], normals[1], normals[2], camera);
            seen[count++] = CullVisible();
        }
        printf("%.4f %.4f %.4f\n", seen[0], seen[1], seen[2]);  // (1000^2 - 800^2) / (1000^2 - 600^2)
    }
    if (!strcmp(name, "plane")) {
        QW rows[3], normal, point;
        for (int row = 0; row < 3; ++row) __builtin_memcpy(&rows[row], kRotation + row * 4, 16);
        const float up[4] = {0, 0, 2, 0}, place[4] = {1, 2, 3, 1};
        __builtin_memcpy(&normal, up, 16); __builtin_memcpy(&point, place, 16);
        LoadPlaneMatrix(rows[0], rows[1], rows[2]);
        LoadPlaneNormal(normal);
        LoadPlanePoint(point);
        StartPlane();
        float lanes[4];
        QW plane = FinishPlane();
        __builtin_memcpy(lanes, &plane, 16);
        printf("%.2f %.2f %.2f distance %.2f\n", lanes[0], lanes[1], lanes[2], lanes[3]);
    }
    return 0;
}
"""

EXPECTED = {
    "inverse": ["scale 0.0000", "rotation 0.0000"],
    "convert_none": ["0.0000"],
    "convert_parent": ["0.0000"],
    "convert_source": ["0.0000"],
    "basis": ["orthonormal 0.0000 first 0.0000"],
    "perpendicular": ["dot 0.0000 length 1.0000"],
    "graph": ["5.0000 5.0000"],
    "mul4": ["6.0 9.0 12.0 1.0 same 1 pointers 1"],
    "transposed": ["identity 0.0000 x 0.0000 y 0.0000"],
    "normalize": ["orthonormal 0.0000 first 0.0000", "scaled 0.0000"],
    "bezier": ["start 0.000 0.000 w 1.0 velocity 1.000 0.000", "end 4.000 2.000 velocity 0.000 1.000", "middle 2.250 0.750"],
    "ballistic": ["2.000 3.000 10.000"],
    "face_under_point": ["1 1 2"],
    "bounds": ["0.0 -1.0 4.0 5.0 radius 5.0"],
    "cull": ["1.0000 0.5625 0.0000"],
    "plane": ["0.48 0.64 0.60 distance 3.56"],
}


def source_checkout():
    candidate = Path(os.environ.get(sly2.SOURCE_ENVIRONMENT) or sly2.DEFAULT_SOURCE).expanduser()
    return candidate if (candidate / sly2.MANIFEST).exists() else None


@unittest.skipUnless(source_checkout() and shutil.which("clang++"), "needs a sly2-decomp checkout and clang++")
class Vu0ServicesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp())
        source = source_checkout().resolve()
        classified = sly2.classify_functions(sly2.read_tsv(source / sly2.MANIFEST), sly2.read_tsv(source / sly2.INLINE_FUNCTIONS),
                                             sly2.read_tsv(source / sly2.BLOCKERS))
        staged = Path(stage_sly2.stage(source, cls.build / "stage", classified)["staged_root"])
        (cls.build / "program.cpp").write_text(PROGRAM)
        command = ["clang++", "-std=c++20", "-w", "-I", str(staged / "include"), "-I", str(HOST), str(cls.build / "program.cpp"),
                   "-o", str(cls.build / "program")]
        done = subprocess.run(command, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.build, ignore_errors=True)

    def test_scenarios(self):
        for name, expected in EXPECTED.items():
            with self.subTest(scenario=name):
                done = subprocess.run([str(self.build / "program"), name], capture_output=True, text=True, timeout=20)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stdout.split("\n")[:-1], expected)


if __name__ == "__main__":
    unittest.main()

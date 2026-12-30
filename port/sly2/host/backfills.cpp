// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of assembly functions of Sly 2's game and SDK code that touch the EE's hardware (backfills.h).

#include "backfills.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <unistd.h>

#include "kernel.h"

extern "C" {
extern unsigned char g_2dded0[];  // the game clock, 0x2DDED0 in retail (include/clock.h of the decompilation)
void InitClock(int* clock);

int func_00233470(const char* first, const char* second, int count) { return std::strncmp(first, second, static_cast<std::size_t>(count)); }
char* func_00233638(char* to, const char* from, int count) { return std::strncpy(to, from, static_cast<std::size_t>(count)); }
int func_002401D8(const char* first, const char* second) { return std::strcmp(first, second); }

void StaticInitClock(void) {
    constexpr std::size_t kRate = 0x08;
    constexpr std::size_t kRateCopy = 0x0C;
    constexpr std::size_t kRateFactors = 0x18;
    constexpr int kRateFactorCount = 9;
    constexpr std::size_t kTicks = 0x48;
    constexpr std::size_t kStartCount = 0x50;

    const std::uint64_t start_count = sly2_host_count_register();
    std::memcpy(g_2dded0 + kStartCount, &start_count, sizeof start_count);
    const std::uint64_t ticks = sly2_host_count_register();
    std::memcpy(g_2dded0 + kTicks, &ticks, sizeof ticks);
    const float one = 1.0f;
    for (int index = 0; index < kRateFactorCount; ++index) {
        std::memcpy(g_2dded0 + kRateFactors + 4 * index, &one, sizeof one);
    }
    std::memcpy(g_2dded0 + kRateCopy, &one, sizeof one);
    std::memcpy(g_2dded0 + kRate, &one, sizeof one);
    InitClock(reinterpret_cast<int*>(g_2dded0));
}

void StartupIop(void) {}

int FInvertMatrix__FiPfT1(int stride, int count, float* source, float* inverse) {
    constexpr int kMaximumCount = 4;
    constexpr float kSmallestPivot = 0.0001f;
    if (count < 1 || count > kMaximumCount || stride < count) return 0;
    float work[kMaximumCount][kMaximumCount];
    float result[kMaximumCount][kMaximumCount];
    for (int row = 0; row < count; ++row) {
        for (int column = 0; column < count; ++column) {
            work[row][column] = source[row * stride + column];
            result[row][column] = row == column ? 1.0f : 0.0f;
        }
    }
    for (int step = 0; step < count; ++step) {
        int pivot = step;
        for (int row = step + 1; row < count; ++row) {
            if (std::fabs(work[row][step]) > std::fabs(work[pivot][step])) pivot = row;
        }
        if (std::fabs(work[pivot][step]) < kSmallestPivot) return 0;
        if (pivot != step) {
            for (int column = 0; column < count; ++column) {
                std::swap(work[step][column], work[pivot][column]);
                std::swap(result[step][column], result[pivot][column]);
            }
        }
        const float divisor = work[step][step];
        for (int column = 0; column < count; ++column) {
            work[step][column] /= divisor;
            result[step][column] /= divisor;
        }
        for (int row = 0; row < count; ++row) {
            if (row == step) continue;
            const float factor = work[row][step];
            for (int column = 0; column < count; ++column) {
                work[row][column] -= factor * work[step][column];
                result[row][column] -= factor * result[step][column];
            }
        }
    }
    for (int row = 0; row < count; ++row) {
        for (int column = 0; column < count; ++column) inverse[row * stride + column] = result[row][column];
    }
    return 1;
}

void InvertMatrix4Affine(float* inverse, const float* matrix) {
    const float* row0 = matrix;
    const float* row1 = matrix + 4;
    const float* row2 = matrix + 8;
    const float* row3 = matrix + 12;
    auto cross = [](const float* left, const float* right, float* out) {
        out[0] = left[1] * right[2] - left[2] * right[1];
        out[1] = left[2] * right[0] - left[0] * right[2];
        out[2] = left[0] * right[1] - left[1] * right[0];
    };
    float cofactor0[3], cofactor1[3], cofactor2[3];  // the cross products of rows 1 and 2, 2 and 0, 0 and 1
    cross(row1, row2, cofactor0);
    cross(row2, row0, cofactor1);
    cross(row0, row1, cofactor2);
    const float determinant = row0[0] * cofactor0[0] + row0[1] * cofactor0[1] + row0[2] * cofactor0[2];
    const float scale = 1.0f / determinant;
    // the transposed cofactors, scaled: the inverse's rows
    float out[16];
    out[0] = cofactor0[0] * scale; out[1] = cofactor1[0] * scale; out[2] = cofactor2[0] * scale; out[3] = 0.0f;
    out[4] = cofactor0[1] * scale; out[5] = cofactor1[1] * scale; out[6] = cofactor2[1] * scale; out[7] = 0.0f;
    out[8] = cofactor0[2] * scale; out[9] = cofactor1[2] * scale; out[10] = cofactor2[2] * scale; out[11] = 0.0f;
    const float negated[3] = {-row3[0], -row3[1], -row3[2]};
    for (int component = 0; component < 3; ++component) {
        out[12 + component] = out[component] * negated[0] + out[4 + component] * negated[1] + out[8 + component] * negated[2];
    }
    out[15] = 1.0f;
    std::memcpy(inverse, out, sizeof out);
}

void expl__static_initialization_and_destruction_0_thunk(void) {}
void InitStaticBitmapB_thunk(void) {}

void CbWrite__15CQueueOutputIpuiPv(void*, unsigned, void*) {}
void func_00242E48(void*) {}

}  // extern "C"

extern "C" float RadNormalize__Ff(float angle);

extern "C" void ConvertOffsetToSpherical(__int128 vector, float* yaw, float* pitch, float* distance) {
    float lanes[4];
    std::memcpy(lanes, &vector, sizeof(lanes));
    const float x = lanes[0];
    const float y = lanes[1];
    const float z = lanes[2];
    // the vector unit squares and adds in single precision: (x*x + y*y) first, then z*z on top
    const float horizontal_squared = x * x + y * y;
    const float horizontal = std::sqrt(std::fabs(horizontal_squared));
    if (yaw != nullptr) *yaw = RadNormalize__Ff(static_cast<float>(std::atan2(static_cast<double>(y), static_cast<double>(x))));
    if (pitch != nullptr) *pitch = RadNormalize__Ff(static_cast<float>(std::atan2(static_cast<double>(z), static_cast<double>(horizontal))));
    if (distance != nullptr) {
        const float squared_x = x * x;
        const float squared_y = y * y;
        const float squared_z = z * z;
        *distance = std::sqrt(std::fabs((squared_x + squared_y) + squared_z));
    }
}

namespace {

// A vector unit's vdiv by a zero divisor leaves the largest finite float, signed like the dividend over the divisor.
float VuReciprocal(float divisor) {
    if (divisor == 0.0f) return 3.4028234663852886e38f;
    return 1.0f / divisor;
}

// axis0 + axis1 * scale, normalised, all four lanes: the unit-vector stage of BuildFrustrum. Lane w starts from 1 (the vector unit's constant register)
// plus axis0's, as vadda with vf0 does, and is scaled like the others.
void NormalisedMix(const float* axis0, const float* axis1, float scale, float* unit) {
    float mixed[4];
    for (int lane = 0; lane < 4; ++lane) {
        const float start = (lane == 3 ? 1.0f : 0.0f) + axis0[lane];
        mixed[lane] = start + axis1[lane] * scale;
    }
    const float squared_x = mixed[0] * mixed[0];
    const float squared_y = mixed[1] * mixed[1];
    const float squared_z = mixed[2] * mixed[2];
    const float length = std::sqrt(std::fabs((squared_x + squared_y) + squared_z));
    const float reciprocal = VuReciprocal(length);
    for (int lane = 0; lane < 4; ++lane) unit[lane] = mixed[lane] * reciprocal;
}

// first x second, in x, y and z, as vopmula and vopmsub leave it; `result` keeps its fourth lane.
void CrossXyz(const float* first, const float* second, float* result) {
    const float forward_x = first[1] * second[2];
    const float forward_y = first[2] * second[0];
    const float forward_z = first[0] * second[1];
    const float backward_x = second[1] * first[2];
    const float backward_y = second[2] * first[0];
    const float backward_z = second[0] * first[1];
    result[0] = forward_x - backward_x;
    result[1] = forward_y - backward_y;
    result[2] = forward_z - backward_z;
}

}  // namespace

extern "C" void BuildFrustrum(float horizontal, float vertical, const float* matrix, float* planes) {
    const float* axis0 = matrix;
    const float* axis1 = matrix + 4;
    const float* axis2 = matrix + 8;
    float unit[4];
    // Copy the sources first: planes may alias nothing, but each row is stored before the next is built.
    float row[4];

    NormalisedMix(axis0, axis1, horizontal, unit);
    for (int lane = 0; lane < 4; ++lane) row[lane] = axis2[lane];
    CrossXyz(axis2, unit, row);
    for (int lane = 0; lane < 4; ++lane) planes[lane] = row[lane];

    NormalisedMix(axis0, axis1, -horizontal, unit);
    CrossXyz(unit, axis2, unit);
    for (int lane = 0; lane < 4; ++lane) planes[4 + lane] = unit[lane];

    NormalisedMix(axis0, axis2, vertical, unit);
    CrossXyz(unit, axis1, unit);
    for (int lane = 0; lane < 4; ++lane) planes[8 + lane] = unit[lane];

    for (int lane = 0; lane < 4; ++lane) row[lane] = axis1[lane];
    NormalisedMix(axis0, axis2, -vertical, unit);
    CrossXyz(axis1, unit, row);
    for (int lane = 0; lane < 4; ++lane) planes[12 + lane] = row[lane];
}

// The game's text output (printf and the like) goes through an OSTRM, a stream of 32-bit fields: the buffer's address and size, the
// position, the file descriptor at 0xC and the byte total at 0x10 (__5OSTRMi, __5OSTRMPvi). The decompilation defines the write call
// as a member of a class with another name and with host-sized fields, so a call by the stream's own name finds nothing. A stream with
// a file descriptor writes to the host's standard error here; a stream over a buffer (sprintf) cannot hold a host address in its
// 32-bit field, and is left to the decompilation's own functions.
struct OSTRM {
    int CbWrite(void* source, int count);
};

int OSTRM::CbWrite(void* source, int count) {
    auto* fields = reinterpret_cast<std::int32_t*>(this);
    if (count <= 0) return 0;
    std::int32_t& total = fields[4];
    const ssize_t written = write(2, source, static_cast<std::size_t>(count));
    if (written <= 0) return 0;
    total += static_cast<std::int32_t>(written);
    return static_cast<int>(written);
}

// Callers that take the inverse as a return value (`MATRIX4 InvertMatrix4Affine(const MATRIX4 *)`) are staged to call this name
// (port/tools/stage_sly2.py inverse_by_value): retail passes the result's address in the first argument register, so it is the
// two-pointer function above, while on a host the compiler's convention for a returned 64-byte structure is another one.
struct MATRIX4 {
    float element[16];
};

struct MATRIX3Q { __int128 row[3]; };

// The rotation about a unit axis from the sine and the cosine of its angle, each in the first lane of its quadword (0x11B480): row i is the
// image of axis i, and the fourth lanes are zero.
extern "C" MATRIX3Q LoadRotateMatrixSinCos(__int128 sine_lanes, __int128 cosine_lanes, __int128 axis_lanes) {
    float sine, cosine, axis[4];
    std::memcpy(&sine, &sine_lanes, sizeof sine);
    std::memcpy(&cosine, &cosine_lanes, sizeof cosine);
    std::memcpy(axis, &axis_lanes, sizeof axis);
    float rows[3][4] = {};
    for (int row = 0; row < 3; ++row) {
        const int next = (row + 1) % 3;
        const int last = (row + 2) % 3;
        const float scaled = axis[row] * (1.0f - cosine);
        rows[row][row] = scaled * axis[row] + cosine;
        rows[row][next] = scaled * axis[next] + axis[last] * sine;
        rows[row][last] = scaled * axis[last] - axis[next] * sine;
    }
    MATRIX3Q result;
    static_assert(sizeof result == sizeof rows, "three quadword rows");
    std::memcpy(&result, rows, sizeof result);
    return result;
}

// The game defines the rotation by an angle as a function that returns its rows (staged as the by-value name); callers that pass the
// result's address themselves come here.
extern "C" MATRIX3Q LoadRotateMatrixRadByValue(__int128 axis, float radians);

extern "C" void* LoadRotateMatrixRad(void* matrix, __int128 axis, float radians) {
    const MATRIX3Q rows = LoadRotateMatrixRadByValue(axis, radians);
    std::memcpy(matrix, &rows, sizeof rows);
    return matrix;
}

extern "C" MATRIX4 InvertMatrix4AffineByValue(const MATRIX4* source) {
    MATRIX4 inverse;
    InvertMatrix4Affine(inverse.element, source->element);
    return inverse;
}

// CStackFrame (several sources declare it as a class with an out-of-line constructor and destructor): the mark it takes on the game's stack allocator is
// all of its state, so the object itself is empty and `this` is only passed along. The constructor and the destructor (in-charge 2: no delete) are retail's
// plain functions.
extern "C" void CStackFrame_Construct(void* frame);
extern "C" void CStackFrame_Destructor(void* frame, int flags);
extern "C" void _ZN11CStackFrameC1Ev(void* self) { CStackFrame_Construct(self); }
extern "C" void _ZN11CStackFrameD1Ev(void* self) { CStackFrame_Destructor(self, 2); }

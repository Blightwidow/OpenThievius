// SPDX-License-Identifier: AGPL-3.0-or-later
// Matrix builders that some callers declare as returning their result by value (port/tools/stage_sly2.py, BY_VALUE_RETURNS): retail
// passes the result's address in the first argument register, so each is a pointer function, while a host returns a large structure by
// another convention. These call the pointer forms.

struct MATRIX4 { float element[16]; };
struct MATRIX3Q { __int128 row[3]; };

// the rotation from a rotation vector, and from Euler angles: the same convention
extern "C" void* LoadRotateMatrix(void* matrix, __int128 rotation);
extern "C" void* LoadRotateMatrixEuler__FP6VECTORP7MATRIX3(void* matrix, __int128 angles);

extern "C" MATRIX3Q LoadRotateMatrixByValue(__int128 rotation) {
    MATRIX3Q rows;
    LoadRotateMatrix(&rows, rotation);
    return rows;
}

extern "C" MATRIX3Q LoadRotateMatrixEuler__FP6VECTORP7MATRIX3ByValue(__int128 angles) {
    MATRIX3Q rows;
    LoadRotateMatrixEuler__FP6VECTORP7MATRIX3(&rows, angles);
    return rows;
}

// the same for the other matrix builders that callers declare by value
extern "C" void* LoadRotateMatrixPanTilt(void* matrix, float pan, float tilt);
extern "C" void* LoadLookAtMatrix(void* matrix, __int128 forward);
extern "C" void* ConvertXfMat(void* matrix, void* from, void* to, const void* rows);
extern "C" void* GetXfLocalRateMatrix(void* matrix, void* transform);
extern "C" void* func_0011C288(void* matrix, __int128 position, const void* rows, float scale);
extern "C" void* func_0022D148(void* matrix, void* first, void* end);

extern "C" MATRIX3Q LoadRotateMatrixPanTiltByValue(float pan, float tilt) {
    MATRIX3Q rows;
    LoadRotateMatrixPanTilt(&rows, pan, tilt);
    return rows;
}

extern "C" MATRIX3Q LoadLookAtMatrixByValue(__int128 forward) {
    MATRIX3Q rows;
    LoadLookAtMatrix(&rows, forward);
    return rows;
}

extern "C" MATRIX3Q ConvertXfMatByValue(void* from, void* to, const void* source) {
    MATRIX3Q rows;
    ConvertXfMat(&rows, from, to, source);
    return rows;
}

extern "C" MATRIX4 GetXfLocalRateMatrixByValue(void* transform) {
    MATRIX4 matrix;
    GetXfLocalRateMatrix(&matrix, transform);
    return matrix;
}

extern "C" MATRIX4 func_0011C288ByValue(__int128 position, const void* rows, float scale) {
    MATRIX4 matrix;
    func_0011C288(&matrix, position, rows, scale);
    return matrix;
}

extern "C" MATRIX4 func_0022D148ByValue(void* first, void* end) {
    MATRIX4 matrix;
    func_0022D148(&matrix, first, end);
    return matrix;
}


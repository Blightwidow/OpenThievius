// SPDX-License-Identifier: AGPL-3.0-or-later
// Matrix builders that some callers declare as returning their result by value (port/tools/stage_sly2.py, BY_VALUE_RETURNS): retail
// passes the result's address in the first argument register, so each is a pointer function, while a host returns a large structure by
// another convention. These call the pointer forms.

struct MATRIX4 { float element[16]; };
struct MATRIX3Q { __int128 row[3]; };


// the same for the other matrix builders that callers declare by value
extern "C" void* ConvertXfMat(void* matrix, void* from, void* to, const void* rows);
extern "C" void* GetXfLocalRateMatrix(void* matrix, void* transform);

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


extern "C" float* InvertMatrix3(float* inverse, const float* matrix);

extern "C" MATRIX3Q InvertMatrix3ByValue(const float* matrix) {
    MATRIX3Q rows;
    InvertMatrix3(reinterpret_cast<float*>(&rows), matrix);
    return rows;
}

// The other way round: the game defines these by value (staged as the by-value names), and some callers pass the result's address.
extern "C" MATRIX3Q BuildRotateVectorsMatrixByValue(__int128 from, __int128 to);
extern "C" MATRIX4 BuildXfSpinRateMatrixByValue(void* transform, const void* rotation, __int128 velocity);
extern "C" MATRIX4 ConvertAloMatByValue(void* from, void* to, const void* matrix);

extern "C" void* BuildRotateVectorsMatrix(void* matrix, __int128 from, __int128 to) {
    *static_cast<MATRIX3Q*>(matrix) = BuildRotateVectorsMatrixByValue(from, to);
    return matrix;
}

extern "C" void* BuildXfSpinRateMatrix(void* matrix, void* transform, const void* rotation, __int128 velocity) {
    *static_cast<MATRIX4*>(matrix) = BuildXfSpinRateMatrixByValue(transform, rotation, velocity);
    return matrix;
}

extern "C" void* ConvertAloMat(void* converted, void* from, void* to, const void* matrix) {
    *static_cast<MATRIX4*>(converted) = ConvertAloMatByValue(from, to, matrix);
    return converted;
}

// The decompilation now defines these by value too.
extern "C" MATRIX4 func_0011C288ByValue(__int128 position, const void* rows, float scale);
extern "C" void* func_0011C288(void* matrix, __int128 position, const void* rows, float scale) {
    *static_cast<MATRIX4*>(matrix) = func_0011C288ByValue(position, rows, scale);
    return matrix;
}
extern "C" MATRIX3Q LoadRotateMatrixEuler__FP6VECTORP7MATRIX3ByValue(__int128 angles);
extern "C" MATRIX3Q LoadRotateMatrixPanTiltByValue(float pan, float tilt);
extern "C" MATRIX4 GetXfChainRateMatrixByValue(void* first, void* end);
extern "C" MATRIX4 BuildXfLocalMatrixByValue(void* transform, __int128 position);
extern "C" MATRIX4 LoadMatrixFromPosRotScaleByValue(__int128 position, void* rotation, float* scale);

extern "C" void* LoadRotateMatrixEuler__FP6VECTORP7MATRIX3(void* matrix, __int128 angles) {
    *static_cast<MATRIX3Q*>(matrix) = LoadRotateMatrixEuler__FP6VECTORP7MATRIX3ByValue(angles);
    return matrix;
}

extern "C" void* LoadRotateMatrixPanTilt(void* matrix, float pan, float tilt) {
    *static_cast<MATRIX3Q*>(matrix) = LoadRotateMatrixPanTiltByValue(pan, tilt);
    return matrix;
}

extern "C" void* GetXfChainRateMatrix(void* matrix, void* first, void* end) {
    *static_cast<MATRIX4*>(matrix) = GetXfChainRateMatrixByValue(first, end);
    return matrix;
}

extern "C" void* BuildXfLocalMatrix(void* matrix, void* transform, __int128 position) {
    *static_cast<MATRIX4*>(matrix) = BuildXfLocalMatrixByValue(transform, position);
    return matrix;
}

extern "C" void* LoadMatrixFromPosRotScale(void* matrix, __int128 position, void* rotation, float* scale) {
    *static_cast<MATRIX4*>(matrix) = LoadMatrixFromPosRotScaleByValue(position, rotation, scale);
    return matrix;
}

extern "C" MATRIX3Q LoadRotateMatrixByValue(__int128 rotation);
extern "C" MATRIX3Q LoadLookAtMatrixByValue(__int128 forward);

extern "C" void* LoadRotateMatrix(void* matrix, __int128 rotation) {
    *static_cast<MATRIX3Q*>(matrix) = LoadRotateMatrixByValue(rotation);
    return matrix;
}

extern "C" void* LoadLookAtMatrix(void* matrix, __int128 forward) {
    *static_cast<MATRIX3Q*>(matrix) = LoadLookAtMatrixByValue(forward);
    return matrix;
}

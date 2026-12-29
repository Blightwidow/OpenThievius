/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of Sly 2 functions that stay assembly in the decompilation because they use VU0 instructions (vu0_services.cpp says what each
   computes and how it was read from retail). The declarations are what the link uses to leave the decompilation's own generated object for the
   function out (port/tools/sly2.py host_service_names); vectors are 128-bit values and the matrices plain float rows. */
#ifndef SLY2_HOST_VU0_SERVICES_H
#define SLY2_HOST_VU0_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

void GreyColor_1ed2d8(void *rgb);
unsigned __int128 GetPerpendicularVector(unsigned __int128 vector);
void *BuildOrthonormalMatrixY__FP6VECTORT0P7MATRIX3(float *matrix, unsigned __int128 direction, unsigned __int128 up);
float *InvertMatrix3(float *inverse, const float *matrix);
void HookupCg__FP2CG(void *graph);
float *MatMulMatTransMat(float *out, const float *first, const float *second);
void NormalizeRotateMatrix3__FP7MATRIX3(float *matrix);
void EvaluateBezierPos__FfffP6VECTORN63(float duration, float time, float scale, unsigned __int128 start, unsigned __int128 startTangent,
                                        unsigned __int128 end, unsigned __int128 endTangent, unsigned __int128 *position,
                                        unsigned __int128 *velocity, unsigned __int128 *acceleration);
struct CG;
struct CGF;
struct CM;
struct SO;
struct CGF *PcgtPointInCgQuick(struct CG *graph, unsigned __int128 point, int any);
unsigned __int128 ConvertCmScreenToWorld(struct CM *camera, unsigned __int128 screen);
unsigned __int128 VelBallistic(unsigned __int128 position, unsigned __int128 target, unsigned __int128 gravity, float time);
void ExtendSoBounds(struct SO *object, unsigned __int128 centre, float radius);
void __ml__FRC7MATRIX4T0(void);
void __ml__FRC7MATRIX4T0ByAddress(void);
void c14D8F8__ml__FRC7MATRIX4T0(void);
void c1A71B0__ml__FRC7MATRIX4T0(void);
void c1CD098__ml__FRC7MATRIX4T0(void);
void c1A5EE8__ml__FRC7MATRIX4T0(void);
void c169AC8__ml__FRC7MATRIX4T0(void);

#ifdef __cplusplus
}
#endif
#endif

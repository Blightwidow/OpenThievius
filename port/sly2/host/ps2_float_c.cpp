// SPDX-License-Identifier: AGPL-3.0-or-later
// The C face of the PS2 float model (common/ps2_float.h) for the Sly 2 host helpers.

#include "common/ps2_float.h"
#include "sly2_host_float.h"

extern "C" {

u32 sly2_host_fadd(u32 first, u32 second) { return openrac::ps2::add(first, second); }
u32 sly2_host_fsub(u32 first, u32 second) { return openrac::ps2::sub(first, second); }
u32 sly2_host_fmul(u32 first, u32 second) { return openrac::ps2::mul(first, second); }
u32 sly2_host_fdiv(u32 first, u32 second) { return openrac::ps2::div(first, second); }
u32 sly2_host_fsqrt(u32 value) { return openrac::ps2::sqrt(value); }
u32 sly2_host_fmax(u32 first, u32 second) { return openrac::ps2::max(first, second); }
u32 sly2_host_fmin(u32 first, u32 second) { return openrac::ps2::min(first, second); }

}  // extern "C"

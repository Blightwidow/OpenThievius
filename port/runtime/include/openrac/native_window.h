/* SPDX-License-Identifier: AGPL-3.0-or-later */
#ifndef OPENRAC_NATIVE_WINDOW_H
#define OPENRAC_NATIVE_WINDOW_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

int openrac_native_window_create(void);
int openrac_native_window_poll_quit(void);
int openrac_native_window_poll_input(void);
int openrac_native_pad_read(int port, unsigned char* report, unsigned int size);
int openrac_native_window_poll_input(void);
int openrac_native_pad_read(int port, unsigned char* report, unsigned int size);
void openrac_native_window_present(void);
void openrac_native_window_frame_complete(void);
void openrac_native_sly_world_mesh_submit(uint32_t world, uint64_t instance,
                                          const float* vertices, uint32_t vertex_count,
                                          uint32_t request, uint32_t owner,
                                          uint32_t part, uint32_t source_mesh,
                                          uint32_t target_tbp, int target_width,
                                          int target_height, int render_target,
                                          const uint8_t* vertex_indices,
                                          const uint8_t* strip_flags,
                                          const float* model, const float* view_projection,
                                          uint64_t prim, int prim_valid,
                                          uint64_t tex0, uint64_t tex1,
                                          uint64_t clamp, uint64_t alpha,
                                          int alpha_valid, uint64_t test);
void openrac_native_window_destroy(void);

#ifdef __cplusplus
}
#endif

#endif

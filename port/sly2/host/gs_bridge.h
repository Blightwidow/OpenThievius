/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The GIF channel into the port's GS front end. The packets the game's DMA chains carry reach the Sly 1 runtime's GIF
   parser (port/runtime/gs_stream.cpp), which decodes the GS register writes into native vertices, and may then reach a
   renderer: the parser hands every packet to openrac_native_renderer_append_gif_stream, which sly2_host_gs_set_renderer
   fills in (where runtime/sdl_renderer.cpp or the direct renderer connects).

   The parser keeps the GS's status register in guest memory at 0x12001000, which here is the register block of
   include/sly2_host_mmio.h: openrac_guest_base is placed so that base + 0x12000000 is the block's GS page, and the
   parser's interrupt (cause 0, the GS) is raised in the kernel model. C and C++. */
#ifndef SLY2_HOST_GS_BRIDGE_H
#define SLY2_HOST_GS_BRIDGE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*Sly2GsRenderer)(void *context, const void *data, size_t bytes, const char *origin);

/* the port's controls */
void sly2_host_gs_connect(void);                                  /* the GIF channel feeds the parser; call once the register block exists */
void sly2_host_gs_disconnect(void);
void sly2_host_gs_set_renderer(Sly2GsRenderer renderer, void *context);
/* a renderer that draws later: `finish` is called before a FINISH reaches the game, to return once what came before it is drawn;
   `hand_over` at the end of a transfer without one, to start drawing what came so far */
void sly2_host_gs_set_finish(void (*finish)(void *context), void (*hand_over)(void *context), void *context);
uint64_t sly2_host_gs_quadwords(void);                            /* quadwords handed to the parser since connect */

#ifdef __cplusplus
}
#endif
#endif

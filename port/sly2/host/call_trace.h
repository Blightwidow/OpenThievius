/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The call trace of the game's functions (call_trace.cpp): empty unless the game units were built with SLY2_TRACE_CALLS set. C and C++. */
#ifndef SLY2_HOST_CALL_TRACE_H
#define SLY2_HOST_CALL_TRACE_H

#ifdef __cplusplus
extern "C" {
#endif

void sly2_host_call_trace_frame(void);               /* a frame was presented: later first calls are stamped with the next number */
int sly2_host_call_trace_dump(const char *path);     /* write the functions in the order they were first called; their count, 0 for none */

#ifdef __cplusplus
}
#endif
#endif

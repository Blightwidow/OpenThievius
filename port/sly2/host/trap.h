/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* What a function without host code does when the game calls it: stop, and say which. The generated stubs of
   port/tools/link_report.py call this, so a link can close before every function exists and the first unimplemented call
   fails loudly by name instead of running on with a made-up result. C and C++. */
#ifndef SLY2_HOST_TRAP_H
#define SLY2_HOST_TRAP_H

#ifdef __cplusplus
extern "C" {
#endif

/* Reports the call on stderr and aborts. A handler (for a diagnostic, or a test) runs first; it must not return a value
   for the caller, so the process aborts when it returns. */
typedef void (*Sly2HostTrapHandler)(const char *name);
void sly2_host_set_trap_handler(Sly2HostTrapHandler handler);
void sly2_host_trap(const char *name);

#ifdef __cplusplus
}
#endif
#endif

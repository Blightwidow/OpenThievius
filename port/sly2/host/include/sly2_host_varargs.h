/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The PS2's variable arguments for a 64-bit host. Retail's gcc 2.95 passes the arguments after the named ones in the
   register save area, one 8-byte slot each, and the game's variadic functions read `__builtin_next_arg(last) - N` as a
   `char *` to the first slot and hand it on (printf's core, the save path builder, the splice argument list). A native
   host passes them its own way, so the staged source asks for the same slots instead: SLY2_FORMAT_ARGUMENTS parses the
   format string to learn each argument's type (an int, a pointer or a double each fill one slot, as on the EE) and
   SLY2_POINTER_ARGUMENTS reads a fixed number of pointer-sized slots, for the callers that take a count or an end
   marker from the arguments themselves. The slots live in a small ring owned by the calling thread, so a slot list stays
   valid until eight more are made. Uses the compiler's own `__builtin_va_*` so it can sit beside a source file's
   `typedef char *va_list`. C and C++. */
#ifndef SLY2_HOST_VARARGS_H
#define SLY2_HOST_VARARGS_H
#ifdef __cplusplus
extern "C" {
#endif
#define SLY2_HOST_ARGUMENT_SLOTS 24
char *sly2_host_format_slots(const void *format, __builtin_va_list arguments);
char *sly2_host_pointer_slots(__builtin_va_list arguments);
#ifdef __cplusplus
}
#endif

#define SLY2_FORMAT_ARGUMENTS(LAST) ({ __builtin_va_list sly2_arguments; __builtin_va_start(sly2_arguments, LAST); \
    char *sly2_slots = sly2_host_format_slots((const void *)(__UINTPTR_TYPE__)(LAST), sly2_arguments); \
    __builtin_va_end(sly2_arguments); sly2_slots; })
#define SLY2_POINTER_ARGUMENTS(LAST) ({ __builtin_va_list sly2_arguments; __builtin_va_start(sly2_arguments, LAST); \
    char *sly2_slots = sly2_host_pointer_slots(sly2_arguments); __builtin_va_end(sly2_arguments); sly2_slots; })
#endif

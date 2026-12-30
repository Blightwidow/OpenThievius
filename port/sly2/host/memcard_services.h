/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of Sly 2's memory card calls (the sceMc* functions of the SDK), which on the console go through the
   IOP: a card is a directory on the host. The protocol is the one the game's own save code (src/memcard) uses: a call
   starts a command and returns 0 when it is queued (a positive number means busy, a negative one an error), and
   sceMcSync then reports the command number and its result; `sceMcSync` returns 1 when a command finished, 0 while one
   runs, -1 when there is none. Commands finish at once here. The result numbers are the ones the game's
   MapMemoryCardErrorCode maps to its error codes: 0 or a count or handle on success, -2 the card is not formatted,
   -3 the card is full, -4 not found, -5 refused, -6 a directory that is not empty, -7 too many files open.

   A card holds directories and files (a name is at most 31 characters, paths begin with '/'), takes space in 1 KiB
   clusters, and has a marker file so Format only ever wipes a directory the port made as a card. The port inserts a
   card with sly2_host_memcard_insert. C and C++.

   A file being written is a copy in `CARD.pending` beside the card until it is closed; then it takes the file's place in one step
   and the one it replaces goes to `CARD.previous`. */
#ifndef SLY2_HOST_MEMCARD_SERVICES_H
#define SLY2_HOST_MEMCARD_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

/* the port's controls */
int sly2_host_memcard_insert(int port, int slot, const char *directory, int formatted); /* 0, or -1 if the directory holds files and is not a card */
void sly2_host_memcard_remove(int port, int slot);
void sly2_host_memcard_set_capacity(int clusters); /* the card's size in 1 KiB clusters, 8192 by default */

/* the calls; a command's data is read and written at once, so a caller's buffer is free as soon as the call returns */
int sceMcInit(void); /* the library's start-up: nothing to start, 0 */
int sceMcGetInfo(int port, int slot, int *type, int *free_clusters, int *formatted); /* type 2 is a PlayStation 2 card */
int sceMcOpen(int port, int slot, const char *path, int mode);                      /* mode: 1 read, 2 write, 0x200 create, 0x400 truncate */
int sceMcClose(int fd);
int sceMcRead(int fd, void *buffer, int size);
int sceMcWrite(int fd, const void *buffer, int size);
int sceMcMkdir(int port, int slot, const char *path);
int sceMcGetEntSpace(int port, int slot, const char *path);
int sceMcDelete(int port, int slot, const char *path);
int sceMcFormat(int port, int slot);
/* A pattern with '*' and '?' in its last component, directories before it exact. Mode 0 starts a listing, 1 continues it;
   the entries are 0x40 bytes (create and modify times at 1 and 9, the size at 0x10, the attributes at 0x14, the name at
   0x20) and the result is how many were written. With no table and a maximum of -1 it counts the matches. */
int sceMcGetDir(int port, int slot, const char *pattern, int mode, int max_entries, void *table);
int sceMcSync(int mode, int *command, int *result);

#ifdef __cplusplus
}
#endif
#endif

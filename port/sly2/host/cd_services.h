/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Host versions of Sly 2's CD calls (the sceCd* functions of the SDK), which on the console go through the IOP: reads
   come from the player's own disc image. The conventions are the game's (src/unsorted/unsorted_14ba30.cpp,
   src/bas, src/cd): sceCdRead returns 1 when it accepted a read and 0 when it did not (the game then syncs, reads the
   error and tries again, so a read with no disc retries until one is opened); sceCdSync(0) waits for the read and
   returns 0, and any other mode returns 1 while a read is running and 0 when none is (reads finish at once here);
   sceCdGetDiskType returns 0x14, a PS2 DVD, which the game requires.

   The image is a cooked ISO of 2048-byte sectors or a raw one of 2352-byte sectors (Mode 1 or Mode 2 Form 1), and a
   logical sector number is the sector's index on the disc. The error codes sceCdGetError returns are the port's: 0 for
   none, 0x31 with no disc and 0x32 for a read past the end of the disc; the game only stores and compares them with
   zero. C and C++. */
#ifndef SLY2_HOST_CD_SERVICES_H
#define SLY2_HOST_CD_SERVICES_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* the port's controls */
int sly2_host_cd_open(const char *image_path); /* 0, or -1 if the image cannot be opened or is not a disc image */
void sly2_host_cd_close(void);
uint32_t sly2_host_cd_sector_count(void);
uint64_t sly2_host_cd_reads(uint64_t *sectors, uint32_t *last_lsn); /* calls of sceCdRead so far, the sectors asked for, the last start sector */

/* the port's own reads, which the counts above leave out; 0 when there is no such file, no disc, or the read fails */
int sly2_host_cd_find_file(const char *path, uint32_t *first_sector, uint32_t *byte_size);
int sly2_host_cd_read_sectors(uint32_t first_sector, uint32_t sectors, void *buffer);

/* the calls */
int sceCdRead(uint32_t lsn, uint32_t sectors, void *buffer, const void *read_mode); /* the mode is three bytes (retries, spindle, data pattern) and unused */
int sceCdSync(int mode);
int sceCdGetError(void);
int sceCdBreak(void);                 /* 1: nothing to stop, which counts as stopped */
int sceCdMmode(int mode);             /* 1 */
int sceCdGetDiskType(void);           /* 0x14 with a disc open, -1 (no disc type) without */
int sceCdDiskReady(int mode);         /* 2 with a disc open, 6 (not ready) without */
int sceCdGetReadPos(void);            /* 0: no read is running */

/* the same functions under the address-named aliases the retail symbol table gives them at their call sites */
int sceCdRead_14BC78(uint32_t lsn, uint32_t sectors, void *buffer, const void *read_mode);
int sceCdSync_14BD30(int mode);
int sceCdSync_1327E0(int mode);

#ifdef __cplusplus
}
#endif
#endif

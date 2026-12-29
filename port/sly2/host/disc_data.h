/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The game data the program takes from the boot executable of the player's own disc: constants, text and the VU1 microprograms that
   sly2-decomp reads by address without defining them. port/tools/disc_data.py writes the table of them into the build. C and C++. */
#ifndef SLY2_HOST_DISC_DATA_H
#define SLY2_HOST_DISC_DATA_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct Sly2DiscDatum {
    void *destination;
    uint32_t address;    /* in the executable's memory */
    uint32_t size;
    uint32_t may_point;  /* 32-bit integers that may be addresses: left alone when one looks like it */
} Sly2DiscDatum;

extern const Sly2DiscDatum sly2_host_disc_data[]; /* ends with a null destination */

/* Copies `table` out of an ELF image. Data past a segment's file bytes (.bss) is left as it is. Returns the entries copied, -1 when the image is
   not a 32-bit little-endian ELF. */
int sly2_host_copy_disc_data(const Sly2DiscDatum *table, const uint8_t *elf, uint32_t elf_size);

/* The same from the disc sly2_host_cd_open opened: 0 entries when its boot executable is not the version the table is for. */
int sly2_host_load_disc_data(void);

#ifdef __cplusplus
}
#endif
#endif

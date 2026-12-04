/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* The movie player's entry point on a host (movie_services.cpp). The build leaves out the game's own object that defines the function
   (a C++ one, `_Z17FPlayQueuedMoviesP5CMpeg`) because its name is listed here (port/tools/sly2_host_build.py). C and C++. */
#ifndef SLY2_HOST_MOVIE_SERVICES_H
#define SLY2_HOST_MOVIE_SERVICES_H

#ifdef __cplusplus
extern "C" {
#endif

struct CMpeg;

int FPlayQueuedMovies(struct CMpeg *pmpeg); /* the queue is dropped and no movie plays: 0, as when the free memory is too small to decode */

#ifdef __cplusplus
}
#endif

#endif

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build the whole staged Sly 2 game with the host and run it to its first stop.

    OPENTHIEVIUS_SOURCE_SLY2=<sly2-decomp> python3 tests/run_sly2_whole_game.py <build directory> [--show]

Stages every unit of sly2-decomp, compiles them for the host, links them with the host services (port/sly2/host), the renderer and
a main program that opens a window, starts the display driver and runs the game's own main (renamed sly2_game_main) on a guest
thread, then runs the program. Units that do not compile on the host (the pointer-to-int ones) and functions nothing defines are
traps, placeholders stand for data the decompilation does not define, and the game stops at the first one it meets or at the first
crash: this is a measure of how far the game's own start-up gets, not a playable build. The build takes a few minutes.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sly2_window_build as b  # noqa: E402

PROGRAM = b.GS_DATA_ALIASES + r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <string>
#include <thread>
#include <atomic>
#include <unistd.h>
#include <functional>
#include <vector>
#include <chrono>
#include <stdlib.h>
#include "display_driver.h"
#include "display_window.h"
#include "dma_address.h"
#include "gs_bridge.h"
#include "kernel.h"
#include "mmio.h"
#include "openrac/native_gs.h"
#include "renderer/renderer.h"
#include "sly2_host_mmio.h"
extern "C" void sly1_native_trace_texture_lookup(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) {}
struct NativeSlyTextureRecords;
extern "C" int sly1_native_get_texture_records(uint32_t, uint32_t, uint32_t, NativeSlyTextureRecords *) { return 0; }
namespace openrac::renderer { unsigned readable(const RenderTarget &target) { return target.framebuffer; } }
int sly2_game_main(int, int);
static std::atomic<bool> g_done{false};
int main(int, char **argv) {
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    openrac_guest_gs_reset();
    sly2_host_gs_connect();
    sly2_host_mmio_start();
    std::string error;
    sly2::host::DisplayWindowConfig config;
    config.hidden = !getenv("SLY2_SHOW");
    config.vsync = false;
    config.picture_width = 512;
    auto window = sly2::host::DisplayWindow::open(config, error);
    if (!window) { printf("no window: %s\n", error.c_str()); return 3; }
    window->connect();
    sly2::host::DisplayDriver driver([&](const std::function<void()> &after_draw) { window->present(after_draw); }, 60.0);
    driver.start();
    sly2_host_set_stack_registrar(sly2_host_dma_register_region);
    std::thread guest([] { sly2_host_adopt_main_thread(SLY2_HOST_DEFAULT_MAIN_PRIORITY); sly2_game_main(0, 0); g_done = true; });
    guest.detach();
    for (int i = 0; i < 600 && !g_done; i++) driver.pump(std::chrono::milliseconds(50));
    printf("vblanks %llu presented %llu\n", (unsigned long long)driver.vblanks(), (unsigned long long)driver.presented());
    fflush(stdout);
    _exit(0);
}
"""


# Two units declare the SDK's file calls as C++ functions (no extern "C"), so they reach for `sceRead(int, int, int)` and `sceClose(int)`:
# the host's C definitions answer them.
ALIASES = (("_Z7sceReadiii", "sceRead"), ("_Z8sceClosei", "sceClose"))


def explore_names():
    """--explore NAME[,NAME...]: functions the run is to treat as doing nothing, to see how far the game goes past one that has no C yet
    (an experiment: the result is not the game's behaviour)."""
    for index, argument in enumerate(sys.argv):
        if argument == "--explore" and index + 1 < len(sys.argv):
            return tuple(name for name in sys.argv[index + 1].split(",") if name)
    return ()


def main():
    build = Path(sys.argv[1])
    shutil.rmtree(build, ignore_errors=True)
    build.mkdir(parents=True)
    modules = (b.HOST_MODULES
               + tuple((name, b.HOST) for name in ("heap", "gs_services", "sdk_services", "varargs", "display_driver", "gifs_virtual", "ps2_float_c",
                                                   "cd_services", "memcard_services", "pad_services", "pad_source", "sound_services", "backfills"))
               + (("disc_reader", b.RUNTIME), ("pad", b.ROOT / "port" / "platform")))
    explored = explore_names()
    program = PROGRAM + "".join('extern "C" void %s() {}\n' % name for name in explored)
    executable = b.build_program(program, build, "whole", units="all", tables=(), host_modules=modules, stubs=True,
                                 defined_by_program=tuple(b.HEAP_DEFINES) + explored, allow_failed=True,
                                 aliases=ALIASES)
    environment = dict(os.environ, **({"SLY2_SHOW": "1"} if "--show" in sys.argv else {}))
    done = subprocess.run([str(executable)], capture_output=True, text=True, timeout=120, env=environment)
    print("exit status", done.returncode)
    print(done.stdout[-800:])
    print("\n".join(line for line in done.stderr.splitlines() if "graphics:" not in line)[-1500:])


if __name__ == "__main__":
    main()

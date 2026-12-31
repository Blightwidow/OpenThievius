// SPDX-License-Identifier: AGPL-3.0-or-later
// The Sly 2 native program: opens the window, starts the display driver and the host services, then runs the game's own main
// (renamed sly2_game_main by the staging) on a guest thread until it returns or dies.
//
//     sly2 [--disc IMAGE] [--card DIRECTORY] [--input FILE] [--show] [--windowed] [--seconds N] [--screenshot FILE.ppm]
//          [--screenshots DIRECTORY] [--fps N]
//
// --disc (or SLY2_DISC) is the retail disc image the game's loader reads; --show (or SLY2_SHOW) opens a visible window and plays
// the sound (SLY2_SPEAKERS plays it without a window); SLY2_AUDIO_FILE names a WAV file that gets the sound while the program
// runs; --seconds stops the program after N seconds (the default is to run until the game ends); --screenshot writes the last
// frame that drew anything (a binary PPM) each second (the program may die of a crash, which skips the end).
// --screenshots keeps such a picture of every second, DIRECTORY/NNNN.ppm (the directory exists), to follow a scene in one run.
// --card (or SLY2_CARD) keeps the saves in that directory; without it a visible window keeps them in the player's data folder
// (host/data_folder.h) and a run without a window has no card. --input (or SLY2_INPUT) holds the controller as
// a script says (host/input_script.h). With a visible window the keyboard and the gamepads play the game (host/player_input.h has
// the keys), beside the script if there is one.
// --fps is how many frames a second the game may show at most, 30 to 1000 (retail's 60 when it is left out): the game waits for them as
// for the television's, and its clock follows the time that passes.
// SLY2_TEXTURE_PACK is a folder of replacement textures and SLY2_DUMP_TEXTURES a folder the game's are written to
// (docs/port/SLY2_TEXTURE_PACKS.md).
// --scale draws at so many times the console's resolution (3; host/gpu_gs.h); 0 is the software GS (host/software_gs.h), the reference.
// The visible window starts on the full screen; --windowed starts it as a window, and Alt+Enter goes from one to the other.
// SLY2_INTERPRET_VU1 leaves the translated VU1 programs (tools/vu1_programs.py) out.
// SLY2_TRACE_FRAMES prints how many frames were shown in each second.
// tools/build_sly2.py builds this file with every staged unit of sly2-decomp (it puts the double-buffer data aliases of
// tests/sly2_window_build.py in front of it). The game defines printf, so this file writes its own messages with write.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <atomic>
#include <chrono>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <vector>
#include <thread>

#include <SDL3/SDL.h>

#include "call_trace.h"
#include "cd_services.h"
#include "data_folder.h"
#include "disc_data.h"
#include "display_driver.h"
#include "display_window.h"
#include "dma_address.h"
#include "gs_bridge.h"
#include "input_script.h"
#include "play_guide.h"
#include "kernel.h"
#include "memcard_services.h"
#include "mmio.h"
#include "openrac/native_gs.h"
#include "pad_source.h"
#include "platform/audio.h"
#include "player_input.h"
#include "renderer/renderer.h"
#include "settings.h"
#include "sly2_host_mmio.h"
#include "sound_mixer.h"
#include "sound_services.h"
#include "texture_files.h"
#include "vu1_native.h"

// the Sly 1 hooks the texture pool offers (live image records) and the adapter sdl_renderer.cpp gives for a multisampled target:
// stand-ins that say there is nothing
extern "C" void sly1_native_trace_texture_lookup(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) {}
struct NativeSlyTextureRecords;
extern "C" int sly1_native_get_texture_records(uint32_t, uint32_t, uint32_t, NativeSlyTextureRecords *) { return 0; }
namespace openrac::renderer { unsigned readable(const RenderTarget &target) { return target.framebuffer; } }

int sly2_game_main(int, char **);
extern "C" float g_sly2_shortest_frame;  // what the game's clock counts for a frame at least: staging put it in the clock's file
extern "C" void sly2_host_run_global_constructors(void);

namespace {

std::atomic<bool> g_game_returned{false};
std::mutex g_frame_mutex;
std::vector<uint8_t> g_last_frame;  // RGBA, top row first, of the last frame that drew something
int g_last_frame_width = 0;
int g_last_frame_height = 0;

void write_screenshot(const char *path) {
    std::lock_guard<std::mutex> lock(g_frame_mutex);
    FILE *file = g_last_frame.empty() ? nullptr : fopen(path, "wb");
    if (!file) return;
    fprintf(file, "P6\n%d %d\n255\n", g_last_frame_width, g_last_frame_height);
    for (size_t pixel = 0; pixel + 3 < g_last_frame.size(); pixel += 4) fwrite(&g_last_frame[pixel], 1, 3, file);
    fclose(file);
}

void say(const char *format, const char *text, long long number) {
    char line[800];
    int length = snprintf(line, sizeof line, format, text, number);
    if (length > 0) write(1, line, (size_t)length < sizeof line ? (size_t)length : sizeof line - 1);
}

}  // namespace

int main(int argument_count, char **arguments) {
    const char *disc = getenv("SLY2_DISC");
    bool show = getenv("SLY2_SHOW") != nullptr;
    bool windowed = false;
    long long seconds = 0;
    long long frames_a_second = 60;
    long long scale = 3;
    bool threads = false;
    const char *calls = nullptr;
    const char *card = getenv("SLY2_CARD");
    const char *input = getenv("SLY2_INPUT");
    const char *screenshot = nullptr;
    const char *screenshots = nullptr;
    for (int index = 1; index < argument_count; index++) {
        if (!strcmp(arguments[index], "--disc") && index + 1 < argument_count) disc = arguments[++index];
        else if (!strcmp(arguments[index], "--show")) show = true;
        else if (!strcmp(arguments[index], "--windowed")) windowed = true;
        else if (!strcmp(arguments[index], "--threads")) threads = true;
        else if (!strcmp(arguments[index], "--calls") && index + 1 < argument_count) calls = arguments[++index];
        else if (!strcmp(arguments[index], "--screenshot") && index + 1 < argument_count) screenshot = arguments[++index];
        else if (!strcmp(arguments[index], "--screenshots") && index + 1 < argument_count) screenshots = arguments[++index];
        else if (!strcmp(arguments[index], "--card") && index + 1 < argument_count) card = arguments[++index];
        else if (!strcmp(arguments[index], "--input") && index + 1 < argument_count) input = arguments[++index];
        else if (!strcmp(arguments[index], "--seconds") && index + 1 < argument_count) seconds = atoll(arguments[++index]);
        else if (!strcmp(arguments[index], "--fps") && index + 1 < argument_count && atoll(arguments[index + 1]) >= 30 && atoll(arguments[index + 1]) <= 1000) frames_a_second = atoll(arguments[++index]);
        else if (!strcmp(arguments[index], "--scale") && index + 1 < argument_count && atoll(arguments[index + 1]) >= 0 && atoll(arguments[index + 1]) <= 8) scale = atoll(arguments[++index]);
        else { say("usage: sly2 [--disc IMAGE] [--card DIRECTORY] [--input FILE] [--show] [--windowed] [--seconds N] [--screenshot FILE.ppm] [--screenshots DIRECTORY] [--threads] [--calls FILE] [--fps 30-1000] [--scale 0-8]%s%lld\n", "", 0); return 2; }
    }
    if (getenv("SLY2_INTERPRET_VU1") == nullptr) sly2::host::use_translated_vu1_programs();
    sly2_host_mmio_reset();
    sly2_host_dma_reset_regions();
    openrac_guest_gs_reset();
    sly2_host_gs_connect();
    sly2_host_mmio_start();
    if (disc) say("disc %s: %lld\n", disc, sly2_host_cd_open(disc));
    if (disc) say("globals filled from the disc%s: %lld\n", "", sly2_host_load_disc_data());
    const std::string data_folder = show ? sly2::host::default_data_folder() : "";
    const std::string save_folder = data_folder + "/saves";
    if (!data_folder.empty()) sly2::host::open_settings(data_folder + "/settings.txt");
    if (!data_folder.empty() && card == nullptr) card = save_folder.c_str();
    if (card && sly2_host_memcard_insert(0, 0, card, 1) != 0) { say("%s is not a memory card: %lld\n", card, 0); return 2; }
    static sly2::host::InputScript script;
    static sly2::host::PlayerInput player;
    static const bool has_script = input != nullptr;
    static const bool has_player = show;
    if (has_script) {
        std::string reason;
        if (!script.load(input, reason)) { say("the input script: %s%lld\n", reason.c_str(), 0); return 2; }
        script.set_action(sly2::host::play_change);
        script.set_task_opened(sly2::host::play_task_opened);
        script.set_find(sly2::host::play_find);
    }
    static std::atomic<uint64_t> reads{0};  // of the controller, by the game, on one thread
    if (has_script || has_player) {
        sly2::host::use_platform_pad([](int port, int slot) {
            static const bool trace = getenv("SLY2_TRACE_PLAY") != nullptr;
            if (port != 0 || slot != 0) return openrac::platform::Pad{};
            if (trace) sly2::host::play_trace(reads);
            if (!has_script) return player.pad();
            const openrac::platform::Pad scripted = script.pad(reads++, sly2::host::play_situation());
            return has_player ? sly2::host::both_pads(scripted, player.pad()) : scripted;
        }, [](int, int, bool small_motor, uint8_t large_motor) { player.set_rumble(small_motor, large_motor); },
        [](int port, int slot) { return port == 0 && slot == 0; });
    }
    static sly2::host::SoundMixer mixer([](uint32_t first, uint32_t count, void *buffer) {
        return sly2_host_cd_read_sectors(first, count, buffer) != 0;
    });
    sly2_host_sound_set_player([](void *context, int command, const void *payload, int size) {
        return static_cast<sly2::host::SoundMixer *>(context)->command(command, payload, size);
    }, &mixer);
    std::string audio_error;
    std::unique_ptr<openrac::platform::AudioOutput> speakers;
    if (show || getenv("SLY2_SPEAKERS")) {
        if (SDL_InitSubSystem(SDL_INIT_AUDIO)) speakers = openrac::platform::AudioOutput::open(audio_error);
        if (!speakers) say("no sound output: %s%lld\n", audio_error.c_str(), 0);
    }
    openrac::platform::AudioOutput *output = speakers.get();
    sly2::host::SoundMixer::Sink sink;
    if (output) sink = [output](const int16_t *samples, int frames) {
        // the mixer's clock and the device's drift apart: what is more than a tenth of a second ahead is left out
        if (output->queued_frames() < sly2::host::SoundMixer::kRate / 10) output->queue({samples, static_cast<size_t>(frames) * 2});
    };
    if (!mixer.start(getenv("SLY2_AUDIO_FILE"), sink)) say("the sound file cannot be written%s%lld\n", "", 0);
    std::string error;
    sly2::host::DisplayWindowConfig config;
    config.hidden = !show;
    config.fullscreen = !windowed;
    config.width = show ? 960 : 640;  // 4:3, the shape the picture is shown at
    config.height = show ? 720 : 480;
    config.vsync = false;
    config.picture_width = 512;
    config.software = true;
    config.scale = static_cast<int>(scale);
    auto window = sly2::host::DisplayWindow::open(config, error);
    if (!window) { say("no window: %s%lld\n", error.c_str(), 0); return 3; }
    window->connect();
    sly2::host::use_texture_folders(getenv("SLY2_TEXTURE_PACK"), getenv("SLY2_DUMP_TEXTURES"));
    if (has_player && !SDL_InitSubSystem(SDL_INIT_GAMEPAD)) say("no gamepads: %s%lld\n", SDL_GetError(), 0);
    if (has_player) window->raise();
    sly2::host::DisplayDriver driver([&](const std::function<void()> &after_draw) {
        window->present([&] {
            sly2_host_call_trace_frame();
            if (after_draw) after_draw();
            if ((!screenshot && !screenshots) || window->last_draws() == 0) return;
            std::lock_guard<std::mutex> lock(g_frame_mutex);
            window->read_frame(g_last_frame, g_last_frame_width, g_last_frame_height);
        });
    }, static_cast<double>(frames_a_second));
    if (frames_a_second > 60) g_sly2_shortest_frame = 1.0f / static_cast<float>(frames_a_second);
    driver.set_capture([&] { window->capture(); });
    driver.start();
    sly2_host_set_stack_registrar(sly2_host_dma_register_region);
    std::thread guest([] {
        sly2_host_adopt_main_thread(SLY2_HOST_DEFAULT_MAIN_PRIORITY);
        sly2_host_run_global_constructors();
        sly2_game_main(0, nullptr);
        g_game_returned = true;
    });
    guest.detach();
    auto started = std::chrono::steady_clock::now();
    auto last_written = started;
    const bool trace_frames = getenv("SLY2_TRACE_FRAMES") != nullptr;
    auto last_counted = started;
    long long frames_counted = 0;
    while (!g_game_returned &&
           (seconds == 0 || std::chrono::steady_clock::now() - started < std::chrono::seconds(seconds))) {
        driver.pump(std::chrono::milliseconds(50));
        // Without this the window never appears, and SIGINT and SIGTERM (which SDL turns into this event) do nothing.
        bool quit = false;
        for (SDL_Event event; SDL_PollEvent(&event);) {
            quit |= event.type == SDL_EVENT_QUIT;
            if (event.type == SDL_EVENT_KEY_DOWN && event.key.scancode == SDL_SCANCODE_RETURN && (event.key.mod & SDL_KMOD_ALT) != 0) {
                if (!event.key.repeat) window->toggle_fullscreen();
                continue;  // not the game's Start
            }
            if (has_player) player.handle_event(event, SDL_GetTicks());
        }
        if (quit) break;
        if (has_player) player.update(SDL_GetTicks());
        if (trace_frames && std::chrono::steady_clock::now() - last_counted >= std::chrono::seconds(1)) {
            last_counted += std::chrono::seconds(1);
            say("frames in second %s%lld", "", std::chrono::duration_cast<std::chrono::seconds>(last_counted - started).count());
            say(": %s%lld\n", "", static_cast<long long>(driver.presented()) - frames_counted);
            frames_counted = static_cast<long long>(driver.presented());
        }
        if ((screenshot || screenshots) && std::chrono::steady_clock::now() - last_written > std::chrono::seconds(1)) {
            if (screenshot) write_screenshot(screenshot);
            if (screenshots) {
                char path[1024];
                snprintf(path, sizeof path, "%s/%04lld.ppm", screenshots,
                         static_cast<long long>(std::chrono::duration_cast<std::chrono::seconds>(std::chrono::steady_clock::now() - started).count()));
                write_screenshot(path);
                if (getenv("SLY2_TRACE_PLAY")) fprintf(stderr, "play: picture %s at read %llu\n", path, static_cast<unsigned long long>(reads.load()));
            }
            last_written = std::chrono::steady_clock::now();
        }
    }
    say("vblanks %s%lld\n", "", (long long)driver.vblanks());
    say("presented %s%lld\n", "", (long long)driver.presented());
    if (screenshot) write_screenshot(screenshot);
    if (calls) say("functions called %s%lld\n", "", (long long)sly2_host_call_trace_dump(calls));
    if (threads) {
        say("gs quadwords %s%lld\n", "", (long long)sly2_host_gs_quadwords());
        say("draws in the last frame %s%lld\n", "", (long long)window->last_draws());
        uint64_t sectors = 0;
        uint32_t last_lsn = 0;
        long long reads = (long long)sly2_host_cd_reads(&sectors, &last_lsn);
        say("cd reads %s%lld\n", "", reads);
        say("cd sectors %s%lld\n", "", (long long)sectors);
        say("cd last lsn %s%lld\n", "", (long long)last_lsn);
        sly2_host_dump_threads(stdout);
    }
    fflush(stdout);
    _exit(0);
}

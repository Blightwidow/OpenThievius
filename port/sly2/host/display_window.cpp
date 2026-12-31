// SPDX-License-Identifier: AGPL-3.0-or-later
// A window for the game's picture: see display_window.h.

#include "display_window.h"

#include <SDL3/SDL.h>

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <span>
#include <utility>

#include "gpu_gs.h"
#include "gs_bridge.h"
#include "mmio.h"
#include "platform/window.h"
#include "renderer/direct.h"
#include "renderer/gl.h"
#include "renderer/renderer.h"
#include "renderer/texture_pool.h"
#include "gs_thread.h"

namespace sly2::host {

struct DisplayWindow::Impl {
    std::unique_ptr<openrac::platform::Platform> platform;
    std::unique_ptr<openrac::platform::Window> window;
    std::unique_ptr<openrac::renderer::TexturePool> textures;
    std::unique_ptr<openrac::renderer::DirectRenderer> direct;
    std::mutex mutex;
    std::vector<std::uint8_t> queued;
    std::vector<std::uint8_t> last;
    bool repeat = false;
    std::unique_ptr<GpuGs> gpu;  // draws for `software`, whose thread uses it: it goes after it
    std::unique_ptr<GsThread> software;
    std::uint64_t primitives_shown = 0;
    unsigned picture = 0, picture_frame = 0;  // the software GS's picture, as a texture and a frame to copy it from
    struct Captured {
        std::vector<std::uint8_t> pixels;
        int columns = 0, lines = 0;
    };
    std::mutex captured_mutex;
    Captured captured;     // the newest; under captured_mutex
    Captured shown;
    bool captures = false;  // capture() is used; under captured_mutex
    std::size_t draws = 0;
    std::size_t vertices = 0;
    // the frame is drawn into a target of the window's size and then copied to the window, so it can be read back whatever the
    // window's state (a hidden window's buffer is not drawn on every system)
    unsigned frame = 0, frame_colour = 0, frame_depth = 0;
    int frame_width = 0, frame_height = 0;

    struct Shown {
        std::uint32_t block, width;
        std::uint8_t psm;
        int x, y, columns, lines;
    };
    // The buffer the display registers show; false when they show none.
    static bool shown_buffer(Shown& shown) {
        constexpr std::uint32_t kPmode = 0x12000000, kSmode2 = 0x12000020, kDispFb1 = 0x12000070, kDisplay1 = 0x12000080, kCircuit = 0x20;
        const auto bits = [](std::uint64_t value, int first, int count) { return static_cast<std::uint32_t>(value >> first & ((std::uint64_t{1} << count) - 1)); };
        const std::uint32_t circuit = (sly2_host_mmio_read64(kPmode) & 2) != 0 ? kCircuit : 0;
        const std::uint64_t buffer = sly2_host_mmio_read64(kDispFb1 + circuit), display = sly2_host_mmio_read64(kDisplay1 + circuit);
        const int columns = static_cast<int>((bits(display, 32, 12) + 1) / (bits(display, 23, 4) + 1));
        int lines = static_cast<int>((bits(display, 44, 11) + 1) / (bits(display, 27, 2) + 1));
        if ((sly2_host_mmio_read64(kSmode2) & 3) == 3) lines /= 2;  // interlaced, each field the whole buffer
        if (columns < 16 || columns > 2048 || lines < 16 || lines > 2048) return false;
        shown = {bits(buffer, 0, 9) * 32, bits(buffer, 9, 6), static_cast<std::uint8_t>(bits(buffer, 15, 5)), static_cast<int>(bits(buffer, 32, 11)),
                 static_cast<int>(bits(buffer, 43, 11)), columns, lines};
        return true;
    }

    void read_software_picture(Captured& into) const {
        Shown buffer;
        if (!shown_buffer(buffer)) return;
        into.columns = buffer.columns;
        into.lines = buffer.lines;
        into.pixels.resize(static_cast<std::size_t>(buffer.columns) * static_cast<std::size_t>(buffer.lines) * 4);
        software->gs().read_drawn(buffer.block, buffer.width, buffer.psm, buffer.x, buffer.y, buffer.columns, buffer.lines, into.pixels.data());
    }

    // What was drawn until now goes to the graphics card, and then the picture is this buffer.
    void show_on_card() {
        Shown buffer;
        if (!shown_buffer(buffer)) return;
        software->with([&](SoftwareGs& gs) {
            gs.draw_queued();
            gpu->show(gs, buffer.block, buffer.width, buffer.psm, buffer.x, buffer.y, buffer.columns, buffer.lines);
        });
    }

    // The newest picture, in its place of the frame.
    void show_software_picture(const PicturePlace& place) {
        using namespace openrac::gl;
        const std::uint64_t primitives = software->gs().primitives();
        draws = vertices = static_cast<std::size_t>(primitives - primitives_shown);
        primitives_shown = primitives;
        if (gpu) {
            bool from_outside;
            {
                std::lock_guard<std::mutex> lock(captured_mutex);
                from_outside = captures;
            }
            if (!from_outside) show_on_card();
            gpu->play();
            gpu->copy_picture(frame, place);
            return;
        }
        {
            std::lock_guard<std::mutex> lock(captured_mutex);
            if (!captures) read_software_picture(captured);
            std::swap(shown, captured);
            if (captures && shown.pixels.empty()) std::swap(shown, captured);  // nothing new: the last one again
            captured.pixels.clear();
        }
        if (shown.pixels.empty()) return;
        const int columns = shown.columns, lines = shown.lines;
        if (picture == 0) {
            glGenTextures(1, &picture);
            glGenFramebuffers(1, &picture_frame);
        }
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, picture);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, columns, lines, 0, GL_RGBA, GL_UNSIGNED_BYTE, shown.pixels.data());
        glBindTexture(GL_TEXTURE_2D, 0);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, picture_frame);
        glFramebufferTexture2D(GL_READ_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, picture, 0);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, frame);
        // the picture's first row is the top
        glBlitFramebuffer(0, lines, columns, 0, place.left, place.bottom, place.right, place.top, GL_COLOR_BUFFER_BIT, GL_LINEAR);
    }

    void ensure_frame(int width, int height) {
        using namespace openrac::gl;
        if (frame != 0 && frame_width == width && frame_height == height) return;
        if (frame != 0) {
            glDeleteFramebuffers(1, &frame);
            glDeleteRenderbuffers(1, &frame_colour);
            glDeleteRenderbuffers(1, &frame_depth);
        }
        glGenFramebuffers(1, &frame);
        glGenRenderbuffers(1, &frame_colour);
        glGenRenderbuffers(1, &frame_depth);
        glBindRenderbuffer(GL_RENDERBUFFER, frame_colour);
        glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, width, height);
        glBindRenderbuffer(GL_RENDERBUFFER, frame_depth);
        glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT24, width, height);
        glBindFramebuffer(GL_FRAMEBUFFER, frame);
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, frame_colour);
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, frame_depth);
        frame_width = width;
        frame_height = height;
    }
};

DisplayWindow::DisplayWindow() : m_impl(std::make_unique<Impl>()) {}

DisplayWindow::~DisplayWindow() {
    disconnect();
    if (m_impl->direct) m_impl->direct->release();
}

std::unique_ptr<DisplayWindow> DisplayWindow::open(const DisplayWindowConfig& config, std::string& error) {
    std::unique_ptr<DisplayWindow> display(new DisplayWindow());
    Impl& impl = *display->m_impl;
    openrac::platform::set_app_metadata("OpenThievius - Sly 2", "open-thievius-sly2");
    impl.platform = std::make_unique<openrac::platform::Platform>(openrac::platform::kVideo);
    if (!impl.platform->ok()) {
        error = impl.platform->error();
        return nullptr;
    }
    openrac::platform::WindowConfig window_config;
    window_config.title = config.title;
    window_config.width = config.width;
    window_config.height = config.height;
    window_config.vsync = config.vsync;
    window_config.hidden = config.hidden;
    window_config.mode = config.fullscreen && !config.hidden ? openrac::platform::DisplayMode::Borderless : openrac::platform::DisplayMode::Windowed;
    window_config.software = openrac::platform::SoftwareRenderer::Allow;
    impl.window = openrac::platform::Window::open(window_config, error);
    if (!impl.window) return nullptr;
    if (!openrac::gl::load(openrac::platform::Window::gl_loader(), error)) return nullptr;
    impl.textures = std::make_unique<openrac::renderer::TexturePool>();
    // The placeholder's GL texture is made now. The renderer makes a texture's GL object at its first use, and a draw that does not
    // read both texture units binds the placeholder to the second: made then, it is bound to whichever unit is active, which put it
    // over the draw's own texture on unit 0 (a textured sprite came out as the placeholder's magenta and black).
    const openrac::renderer::TextureHandle placeholder = impl.textures->placeholder();
    impl.textures->prepare(std::span<const openrac::renderer::TextureHandle>(&placeholder, 1));
    int width = 0, height = 0;
    impl.repeat = config.repeat_last_frame;
    impl.window->drawable_size(width, height);
    openrac::renderer::RenderState state{*impl.textures, {0, width, height}};
    // The game draws its frames in turn into two buffers, at GS block 0 and at this one (its FRAME registers): both are the picture.
    openrac::renderer::g_draw_buffer_block = 0x700;
    impl.direct = std::make_unique<openrac::renderer::DirectRenderer>(
        "sly2-direct", openrac::renderer::Bucket::Hud,
        openrac::renderer::DirectConfig{config.picture_width, config.picture_height, 0}, openrac::renderer::DirectRenderer::Input::Gif);
    if (!impl.direct->init(state, error)) return nullptr;
    if (config.software) impl.software = std::make_unique<GsThread>();
    if (config.software && config.scale > 0) {
        impl.gpu = std::make_unique<GpuGs>();
        std::string reason;
        if (impl.gpu->open(openrac::platform::Window::gl_loader(), config.scale, reason)) {
            impl.software->with([&](SoftwareGs& gs) { gs.set_drawer(impl.gpu.get()); });
        } else {
            std::fprintf(stderr, "[warn] the graphics card does not draw, the software GS does: %s\n", reason.c_str());
            impl.gpu.reset();
        }
    }
    return display;
}

// SLY2_DUMP_PACKETS=FILE in the environment: every packet of the run, one after another, to draw again or to read a frame's raw registers
// (some 20 MB for each second of play). With SLY2_DUMP_AFTER=SECONDS the packets start that long after the first one, and FILE.memory
// holds the software GS's local memory at that moment: the textures and palettes that packets of before have left there.
static void dump_packets(const void* data, std::size_t bytes, GsThread* software) {
    static const char* path = std::getenv("SLY2_DUMP_PACKETS");
    if (path == nullptr) return;
    static const auto start = std::chrono::steady_clock::now();
    static const double after = std::getenv("SLY2_DUMP_AFTER") != nullptr ? std::atof(std::getenv("SLY2_DUMP_AFTER")) : 0;
    if (std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count() < after) return;
    static std::FILE* file = [&] {
        if (after > 0 && software != nullptr) {
            software->finish();
            software->with([](SoftwareGs& gs) {
                std::FILE* memory = std::fopen((std::string(path) + ".memory").c_str(), "wb");
                if (memory == nullptr) return;
                std::fwrite(gs.memory(), 1, kGsMemoryBytes, memory);
                std::fclose(memory);
            });
        }
        return std::fopen(path, "wb");
    }();
    if (file != nullptr) std::fwrite(data, 1, bytes, file);
}

void DisplayWindow::capture() {
    if (!m_impl->software) return;
    {
        std::lock_guard<std::mutex> lock(m_impl->captured_mutex);
        m_impl->captures = true;
    }
    if (m_impl->gpu) return m_impl->show_on_card();
    std::lock_guard<std::mutex> lock(m_impl->captured_mutex);
    m_impl->read_software_picture(m_impl->captured);
}

void DisplayWindow::connect() {
    sly2_host_gs_set_renderer(
        [](void* context, const void* data, size_t bytes, const char*) {
            auto* impl = static_cast<Impl*>(context);
            const auto* begin = static_cast<const std::uint8_t*>(data);
            dump_packets(data, bytes, impl->software.get());
            if (impl->software) return impl->software->gif(data, bytes);
            std::lock_guard<std::mutex> lock(impl->mutex);
            impl->queued.insert(impl->queued.end(), begin, begin + bytes);
        },
        m_impl.get());
    if (m_impl->software) {
        sly2_host_gs_set_finish([](void* context) { static_cast<GsThread*>(context)->finish(); },
                                [](void* context) { static_cast<GsThread*>(context)->hand_over(); }, m_impl->software.get());
    }
}

void DisplayWindow::disconnect() {
    sly2_host_gs_set_finish(nullptr, nullptr, nullptr);
    sly2_host_gs_set_renderer(nullptr, nullptr);
}

// SLY2_TRACE_DRAWS set in the environment: what each draw of a frame is, in order, to find what covers a picture or why a draw does not show.
static void trace_draws(const openrac::renderer::GifInterpreter& interpreter, bool accepted) {
    const auto& vertices = interpreter.vertices();
    std::fprintf(stderr, "frame: %zu draws, %zu vertices, accepted %d %s\n", interpreter.draws().size(), vertices.size(), accepted, interpreter.error().c_str());
    for (const auto& draw : interpreter.draws()) {
        if (draw.count == 0 || draw.first + draw.count > vertices.size()) continue;
        float low_x = vertices[draw.first].x, high_x = low_x, low_y = vertices[draw.first].y, high_y = low_y;
        for (std::uint32_t index = draw.first; index < draw.first + draw.count; ++index) {
            low_x = std::min(low_x, vertices[index].x);
            high_x = std::max(high_x, vertices[index].x);
            low_y = std::min(low_y, vertices[index].y);
            high_y = std::max(high_y, vertices[index].y);
        }
        const auto& state = draw.state;
        const auto& vertex = vertices[draw.first];
        std::fprintf(stderr,
                     "  draw %u+%u x %.2f..%.2f y %.2f..%.2f z %.4f rgba %u,%u,%u,%u fog %.2f texture %u target %#x source %#x blend %d(%d%d%d%d,%d) "
                     "alpha test %d/%d ref %d fail %d date %d/%d depth test %d write %d mask %#x\n",
                     draw.first, draw.count, low_x, high_x, low_y, high_y, vertex.z, vertex.rgba[0], vertex.rgba[1], vertex.rgba[2], vertex.rgba[3],
                     vertex.fog, state.textured ? static_cast<unsigned>(state.texture) : 0u, state.target, state.source, state.blend, int(state.alpha.a),
                     int(state.alpha.b), int(state.alpha.c), int(state.alpha.d), int(state.alpha.fix), int(state.test.ate), int(state.test.atst),
                     int(state.test.aref), int(state.test.afail), int(state.test.date), int(state.test.datm), int(state.test.ztst), int(state.depth_write),
                     state.fbmsk);
    }
}

std::size_t DisplayWindow::present(const std::function<void()>& after_draw) {
    using namespace openrac::gl;
    std::vector<std::uint8_t> packets;
    {
        std::lock_guard<std::mutex> lock(m_impl->mutex);
        packets.swap(m_impl->queued);
        if (packets.empty() && m_impl->repeat) packets = m_impl->last;
        else if (m_impl->repeat) m_impl->last = packets;
    }
    int width = 0, height = 0;
    m_impl->window->drawable_size(width, height);
    m_impl->ensure_frame(width, height);
    glBindFramebuffer(GL_FRAMEBUFFER, m_impl->frame);
    glViewport(0, 0, width, height);
    glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    glClearDepth(0.0);  // the chip's depth is reversed: bigger is nearer, and the frame starts at 0
    glDepthMask(1);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
    if (m_impl->software) m_impl->show_software_picture(place_picture(width, height));
    if (!packets.empty()) {
        openrac::renderer::RenderState state{*m_impl->textures, {m_impl->frame, width, height}};
        openrac::renderer::FrameInput input;
        input.packets[static_cast<std::size_t>(openrac::renderer::Bucket::Hud)] = std::span<const std::uint8_t>(packets);
        m_impl->direct->set_frame_input(&input);
        const bool accepted = m_impl->direct->submit(packets);
        m_impl->draws = m_impl->direct->interpreter().draws().size();
        m_impl->vertices = m_impl->direct->interpreter().vertices().size();
        if (std::getenv("SLY2_TRACE_DRAWS") != nullptr) trace_draws(m_impl->direct->interpreter(), accepted);
        if (accepted) m_impl->direct->flush(state);
        m_impl->direct->set_frame_input(nullptr);
    }

    if (after_draw) after_draw();
    glBindFramebuffer(GL_READ_FRAMEBUFFER, m_impl->frame);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, 0);
    glBlitFramebuffer(0, 0, width, height, 0, 0, width, height, GL_COLOR_BUFFER_BIT, GL_NEAREST);
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    m_impl->window->swap();
    return packets.size();
}

bool DisplayWindow::read_pixel(int x, int y, std::uint8_t rgba[4]) {
    int width = 0, height = 0;
    m_impl->window->drawable_size(width, height);
    if (x < 0 || y < 0 || x >= width || y >= height) return false;
    openrac::gl::glBindFramebuffer(openrac::gl::GL_READ_FRAMEBUFFER, m_impl->frame);
    openrac::gl::glReadPixels(x, height - 1 - y, 1, 1, openrac::gl::GL_RGBA, openrac::gl::GL_UNSIGNED_BYTE, rgba);
    return openrac::gl::glGetError() == 0;
}

std::size_t DisplayWindow::last_draws() const { return m_impl->draws; }
std::size_t DisplayWindow::last_vertices() const { return m_impl->vertices; }

void DisplayWindow::raise() {
    SDL_ShowWindow(m_impl->window->sdl());
    SDL_RaiseWindow(m_impl->window->sdl());
    show_cursor_in_window();
}

void DisplayWindow::toggle_fullscreen() {
    using openrac::platform::DisplayMode;
    m_impl->window->set_display_mode(m_impl->window->display_mode() == DisplayMode::Windowed ? DisplayMode::Borderless : DisplayMode::Windowed);
    show_cursor_in_window();
}

void DisplayWindow::show_cursor_in_window() {
    if (m_impl->window->display_mode() == openrac::platform::DisplayMode::Windowed) SDL_ShowCursor();
    else SDL_HideCursor();
}

bool DisplayWindow::read_frame(std::vector<std::uint8_t>& rgba, int& width, int& height) {
    m_impl->window->drawable_size(width, height);
    rgba.assign(static_cast<std::size_t>(width) * static_cast<std::size_t>(height) * 4, 0);
    openrac::gl::glBindFramebuffer(openrac::gl::GL_READ_FRAMEBUFFER, m_impl->frame);
    openrac::gl::glReadPixels(0, 0, width, height, openrac::gl::GL_RGBA, openrac::gl::GL_UNSIGNED_BYTE, rgba.data());
    if (openrac::gl::glGetError() != 0) return false;
    // GL's rows start at the bottom
    const std::size_t row = static_cast<std::size_t>(width) * 4;
    std::vector<std::uint8_t> swapped(row);
    for (int top = 0, bottom = height - 1; top < bottom; ++top, --bottom) {
        std::copy(rgba.begin() + top * row, rgba.begin() + (top + 1) * row, swapped.begin());
        std::copy(rgba.begin() + bottom * row, rgba.begin() + (bottom + 1) * row, rgba.begin() + top * row);
        std::copy(swapped.begin(), swapped.end(), rgba.begin() + bottom * row);
    }
    return true;
}

int DisplayWindow::drawable_width() const {
    int width = 0, height = 0;
    m_impl->window->drawable_size(width, height);
    return width;
}

int DisplayWindow::drawable_height() const {
    int width = 0, height = 0;
    m_impl->window->drawable_size(width, height);
    return height;
}

const std::string& DisplayWindow::renderer_name() const { return m_impl->window->gl_renderer(); }

}  // namespace sly2::host

// SPDX-License-Identifier: AGPL-3.0-or-later
// A window for the game's picture: see display_window.h.

#include "display_window.h"

#include <SDL3/SDL.h>

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <span>
#include <utility>

#include "gs_bridge.h"
#include "platform/window.h"
#include "renderer/direct.h"
#include "renderer/gl.h"
#include "renderer/renderer.h"
#include "renderer/texture_pool.h"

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
    std::size_t draws = 0;
    std::size_t vertices = 0;
    // the frame is drawn into a target of the window's size and then copied to the window, so it can be read back whatever the
    // window's state (a hidden window's buffer is not drawn on every system)
    unsigned frame = 0, frame_colour = 0, frame_depth = 0;
    int frame_width = 0, frame_height = 0;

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
    return display;
}

void DisplayWindow::connect() {
    sly2_host_gs_set_renderer(
        [](void* context, const void* data, size_t bytes, const char*) {
            auto* impl = static_cast<Impl*>(context);
            std::lock_guard<std::mutex> lock(impl->mutex);
            const auto* begin = static_cast<const std::uint8_t*>(data);
            impl->queued.insert(impl->queued.end(), begin, begin + bytes);
        },
        m_impl.get());
}

void DisplayWindow::disconnect() { sly2_host_gs_set_renderer(nullptr, nullptr); }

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

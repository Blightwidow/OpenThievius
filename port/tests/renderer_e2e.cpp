// SPDX-License-Identifier: AGPL-3.0-or-later
// Asset-free end-to-end check of the native GIF-to-OpenGL display path.
#include "platform/window.h"
#include "sly1/projection.h"
#include "renderer/direct.h"
#include "renderer/gl.h"
#include "renderer/texture_pool.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

namespace {
// A point on the right/top frustum edges must reach (+1,+1) after
// perspective division, including at a non-unit camera distance.
static_assert([] {
    constexpr float tangent_y = 0.5f, tangent_x = 0.75f, distance = 8.0f;
    float projection[16]{};
    projection[0] = 640.0f / (4096.0f * tangent_x);
    projection[5] = 224.0f / (4096.0f * tangent_y);
    projection[10] = -1.0f;
    projection[11] = 1.0f;
    projection[14] = 2.0f;
    sly1::field_to_clip(projection);
    const float w = distance * projection[11];
    return distance * tangent_x * projection[0] == w &&
           -distance * tangent_y * projection[5] == w &&
           projection[10] == -1.0f && projection[14] == 2.0f;
}());

void append_u64(std::vector<std::uint8_t>& bytes, std::uint64_t value) {
    for (unsigned i = 0; i != 8; ++i) bytes.push_back(static_cast<std::uint8_t>(value >> (i * 8)));
}

std::vector<std::uint8_t> display_packet() {
    // A real GIF PACKED A+D tag sets scissor, primitive, colour, and XYZ.
    std::vector<std::uint8_t> packet;
    packet.reserve(112);
    append_u64(packet, 6ull | (1ull << 15) | (1ull << 60)); // six PACKED A+D writes
    append_u64(packet, 0xE);
    append_u64(packet, (63ull << 16) | (63ull << 48));
    append_u64(packet, 0x40); // SCISSOR1
    append_u64(packet, 32256ull | (32256ull << 32));
    append_u64(packet, 0x18); // XYOFFSET1: centre the 64x64 target
    append_u64(packet, 32256ull | (32256ull << 32));
    append_u64(packet, 0x19); // XYOFFSET2
    append_u64(packet, 0x3F80000080000080ull);
    append_u64(packet, 0x01); // RGBAQ
    append_u64(packet, 0x8); // Gouraud point
    append_u64(packet, 0x00); // PRIM
    append_u64(packet, 0xFFFFFFFF80008000ull);
    append_u64(packet, 0x05); // XYZ2 at (32, 32)
    return packet;
}
} // namespace

int main() {
    using namespace openrac;
    platform::Platform::use_offscreen_video();
    platform::Platform platform_instance(platform::kVideo);
    if (!platform_instance.ok()) {
        std::fprintf(stderr, "SDL offscreen startup failed: %s\n", platform_instance.error().c_str());
        return 1;
    }
    platform::WindowConfig window_config;
    window_config.title = "OpenThievius renderer E2E";
    window_config.width = 64;
    window_config.height = 64;
    window_config.hidden = true;
    window_config.vsync = false;
    window_config.resizable = false;
    std::string error;
    auto window = platform::Window::open(window_config, error);
    if (!window) {
        std::fprintf(stderr, "offscreen OpenGL window failed: %s\n", error.c_str());
        return 1;
    }
    if (!gl::load(window->gl_loader(), error)) {
        std::fprintf(stderr, "OpenGL entry-point loading failed: %s\n", error.c_str());
        return 1;
    }

    renderer::TexturePool textures;
    renderer::RenderState state{textures};
    state.target.width = 64;
    state.target.height = 64;
    renderer::DirectRenderer direct("E2E direct renderer", renderer::Bucket::Hud,
                                    {.screen_width = 64, .screen_height = 64});
    if (!direct.init(state, error)) {
        std::fprintf(stderr, "direct renderer initialization failed: %s\n", error.c_str());
        return 1;
    }
    gl::glViewport(0, 0, 64, 64);
    gl::glClearColor(0, 0, 0, 1);
    gl::glClear(gl::GL_COLOR_BUFFER_BIT | gl::GL_DEPTH_BUFFER_BIT);
    const auto packet = display_packet();
    if (!direct.submit(packet)) {
        std::fprintf(stderr, "GIF packet rejected: %s\n", direct.interpreter().error().c_str());
        return 1;
    }
    const auto vertex_count = direct.interpreter().vertices().size();
    if (vertex_count != 6 || direct.interpreter().draws().empty()) {
        std::fprintf(stderr, "GIF decode mismatch: vertices=%zu draws=%zu\n", vertex_count,
                     direct.interpreter().draws().size());
        return 1;
    }
    direct.flush(state);
    std::array<std::uint8_t, 64 * 64 * 4> pixels{};
    gl::glReadPixels(0, 0, 64, 64, gl::GL_RGBA, gl::GL_UNSIGNED_BYTE, pixels.data());
    direct.release();
    std::size_t colored = 0;
    std::uint8_t max_red = 0;
    for (std::size_t i = 0; i < pixels.size(); i += 4) {
        max_red = std::max(max_red, pixels[i]);
        if (pixels[i] > 100 && pixels[i + 1] < 30 && pixels[i + 2] < 30) ++colored;
    }
    if (colored < 1) {
        std::fprintf(stderr, "render output mismatch: red pixels=%zu max red=%u\n", colored,
                     static_cast<unsigned>(max_red));
        return 1;
    }
    std::printf("ok: %s; decoded one GS point into 6 vertices (%zu red framebuffer pixels)\n",
                window->gl_renderer().c_str(), colored);
    return 0;
}

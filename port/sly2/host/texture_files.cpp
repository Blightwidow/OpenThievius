// SPDX-License-Identifier: AGPL-3.0-or-later
// The texture pack's PNG files: see texture_files.h.

#include "texture_files.h"

#include <cstdio>
#include <cstring>
#include <filesystem>

#include <SDL3/SDL.h>

#include "renderer/texture_pack.h"

namespace sly2::host {

namespace {

using openrac::renderer::Rgba8Image;

std::optional<Rgba8Image> load_png(const std::filesystem::path& file) {
#if SDL_VERSION_ATLEAST(3, 4, 0)
    SDL_Surface* read = SDL_LoadPNG(file.string().c_str());
    if (read == nullptr) return std::nullopt;
    SDL_Surface* surface = SDL_ConvertSurface(read, SDL_PIXELFORMAT_RGBA32);
    SDL_DestroySurface(read);
    if (surface == nullptr) return std::nullopt;
    Rgba8Image image(surface->w, surface->h);
    const std::size_t row = static_cast<std::size_t>(image.width) * 4;
    for (int y = 0; y < image.height; ++y)
        std::memcpy(&image.pixels[y * row], static_cast<const std::uint8_t*>(surface->pixels) + static_cast<std::size_t>(y) * surface->pitch, row);
    SDL_DestroySurface(surface);
    return image;
#else
    (void)file;
    return std::nullopt;
#endif
}

bool save_png(const std::filesystem::path& file, const Rgba8Image& image) {
#if SDL_VERSION_ATLEAST(3, 4, 0)
    SDL_Surface* surface = SDL_CreateSurfaceFrom(image.width, image.height, SDL_PIXELFORMAT_RGBA32, const_cast<std::uint8_t*>(image.pixels.data()), image.width * 4);
    if (surface == nullptr) return false;
    const bool saved = SDL_SavePNG(surface, file.string().c_str());
    SDL_DestroySurface(surface);
    return saved;
#else
    (void)file;
    (void)image;
    return false;
#endif
}

}  // namespace

void use_texture_folders(const char* pack, const char* dump, bool read_ahead) {
    const std::filesystem::path pack_folder = pack != nullptr ? pack : "", dump_folder = dump != nullptr ? dump : "";
    if (pack_folder.empty() && dump_folder.empty()) return;
#if !SDL_VERSION_ATLEAST(3, 4, 0)
    std::fprintf(stderr, "[warn] texture packs need SDL 3.4 or later\n");
#endif
    openrac::renderer::texture_pack::configure(pack_folder, dump_folder, {load_png, save_png}, {.read_ahead = read_ahead});
}

}  // namespace sly2::host

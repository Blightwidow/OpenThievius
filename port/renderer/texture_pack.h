// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (c) 2026 the OpenRAC contributors
//
// Texture packs (docs/port/TEXTURE_PACKS.md): a folder of PNGs, each named by the hash of the
// texture it replaces (its size and RGBA texels as the port converted them), at any size. The
// level's textures (scene/level.cpp) and the 2D layer's uploads (texture_pool.cpp) both ask here.
// With a dump folder, every texture is written there once, by the same name, for pack makers.
#pragma once

#include <cstdint>
#include <filesystem>
#include <memory>
#include <optional>
#include <string>

#include "renderer/texture.h"

namespace openrac::renderer::texture_pack {

// Reading and writing PNGs, from the program (the renderer itself links no image library).
struct Io {
    std::optional<Rgba8Image> (*load)(const std::filesystem::path& file) = nullptr;
    bool (*save)(const std::filesystem::path& file, const Rgba8Image& image) = nullptr;
};

// A replacement's largest width or height; a larger picture is refused.
inline constexpr int kLargestSide = 4096;

// The bytes of pictures kept in memory once read; the least recently used go first. The console
// this port aims at (Steam Deck) shares its memory with the graphics card.
inline constexpr std::size_t kMaxKeptBytes = std::size_t{512} << 20;

struct Options {
    bool read_ahead = true;  // read the pack's pictures before they are asked for, smallest first
    std::size_t budget = kMaxKeptBytes;
};

// The pack's folder (empty or missing: none) and the dump folder (empty: no dump). The pack's
// file names are read once here.
void configure(const std::filesystem::path& pack, const std::filesystem::path& dump, Io io, Options options = {});

// Whether there is a pack or a dump folder.
bool active();

// The 64-bit hash a texture is known by (FNV-1a over its width, height and texels).
std::uint64_t image_hash(const Rgba8Image& image);

// Its file name: 16 lowercase hex digits and ".png".
std::string file_name(std::uint64_t hash);

// Writes `image`, whose hash is `hash`, to the dump folder, once. Does nothing without one.
void dump(const Rgba8Image& image, std::uint64_t hash);

struct Fetched {
    std::shared_ptr<const Rgba8Image> picture;  // null: the pack has none, or it is still being read
    bool loading = false;                       // ask again
    std::uint8_t lowest_alpha = 255;            // of the picture
};

// The pack's picture for `hash`, without waiting for the disk: one not kept yet is read on the
// reader thread, before the pictures read ahead.
Fetched fetch(std::uint64_t hash);

// Waits until the reader thread has nothing left to read (tests).
void wait_idle();

// `image` replaced by the pack's picture of it, when the pack has one (true); dumped first when
// dumping. A pack file that cannot be read leaves the image as it was.
bool replace(Rgba8Image& image);

// How many textures the pack replaced so far.
unsigned replaced_count();

}  // namespace openrac::renderer::texture_pack

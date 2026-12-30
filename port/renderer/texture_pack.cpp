// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (c) 2026 the OpenRAC contributors
#include "renderer/texture_pack.h"

#include <algorithm>
#include <condition_variable>
#include <deque>
#include <format>
#include <mutex>
#include <set>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "common/log.h"

namespace openrac::renderer::texture_pack {
namespace {

namespace fs = std::filesystem;

struct Kept {
    std::shared_ptr<const Rgba8Image> picture;
    std::uint8_t lowest_alpha;
    std::uint64_t used;
};

struct State {
    std::mutex lock;  // levels load on another thread than the 2D layer converts on
    Io io;
    std::unordered_map<std::uint64_t, fs::path> files;  // the pack's pictures by hash
    fs::path dump;
    std::set<std::uint64_t> dumped;
    unsigned replaced = 0;

    Options options;
    std::unordered_map<std::uint64_t, Kept> kept;
    std::size_t kept_bytes = 0;
    std::uint64_t uses = 0;

    std::thread reader;
    std::condition_variable work, idle;
    std::deque<std::uint64_t> urgent, ahead;  // hashes to read: waited for, and read before that
    std::unordered_set<std::uint64_t> asked;  // in `urgent` or being read for it
    bool reading = false, stopping = false;

    ~State() { stop(); }

    void stop() {
        {
            const std::lock_guard guard(lock);
            stopping = true;
        }
        work.notify_all();
        if (reader.joinable()) {
            reader.join();
        }
        stopping = false;
    }
};

State& state() {
    static State s;
    return s;
}

// A pack file's hash from its name, or nothing when it is not one.
std::optional<std::uint64_t> hash_of(const fs::path& file) {
    const std::string stem = file.stem().string();
    if (file.extension() != ".png" || stem.size() != 16) {
        return {};
    }
    std::uint64_t value = 0;
    for (const char c : stem) {
        const int digit = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
        if (digit < 0) {
            return {};
        }
        value = value << 4 | static_cast<std::uint64_t>(digit);
    }
    return value;
}

// The picture in `file`, or null when it cannot be used (the log says so). No lock is needed.
std::shared_ptr<const Rgba8Image> read(const Io& io, const fs::path& file) {
    auto picture = io.load != nullptr ? io.load(file) : std::nullopt;
    if (!picture || picture->pixels.empty() || picture->width > kLargestSide || picture->height > kLargestSide) {
        log::warn("texture pack: {} cannot be read or is too large; the original is kept", file.string());
        return nullptr;
    }
    return std::make_shared<const Rgba8Image>(std::move(*picture));
}

std::uint8_t lowest_alpha_of(const Rgba8Image& image) {
    std::uint8_t lowest = 255;
    for (std::size_t index = 3; index < image.pixels.size(); index += 4) {
        lowest = std::min(lowest, image.pixels[index]);
    }
    return lowest;
}

// Keeps a picture just read; the lock is held. One waited for makes room by dropping the least
// recently used; one read ahead never does. False when it is not kept.
bool keep(State& s, std::uint64_t hash, Kept entry, bool waited_for) {
    if (s.kept.contains(hash)) {
        return true;
    }
    const std::size_t bytes = entry.picture->pixels.size();
    if (bytes > s.options.budget || (!waited_for && s.kept_bytes + bytes > s.options.budget)) {
        return false;
    }
    while (s.kept_bytes + bytes > s.options.budget) {
        const auto oldest = std::min_element(s.kept.begin(), s.kept.end(), [](const auto& a, const auto& b) { return a.second.used < b.second.used; });
        s.kept_bytes -= oldest->second.picture->pixels.size();
        s.kept.erase(oldest);
    }
    entry.used = ++s.uses;
    s.kept_bytes += bytes;
    s.kept.emplace(hash, std::move(entry));
    return true;
}

void run_reader() {
    State& s = state();
    std::unique_lock guard(s.lock);
    while (!s.stopping) {
        const bool waited_for = !s.urgent.empty();
        auto& queue = waited_for ? s.urgent : s.ahead;
        if (queue.empty()) {
            s.reading = false;
            s.idle.notify_all();
            s.work.wait(guard, [&] { return s.stopping || !s.urgent.empty() || !s.ahead.empty(); });
            continue;
        }
        s.reading = true;
        const std::uint64_t hash = queue.front();
        queue.pop_front();
        const auto found = s.files.find(hash);
        if (found != s.files.end() && !s.kept.contains(hash)) {
            const fs::path file = found->second;
            const Io io = s.io;
            guard.unlock();
            auto picture = read(io, file);
            const std::uint8_t lowest = picture ? lowest_alpha_of(*picture) : 0;
            guard.lock();
            if (!picture) {
                s.files.erase(hash);
            } else if (!keep(s, hash, {std::move(picture), lowest, 0}, waited_for) && !waited_for) {
                s.ahead.clear();  // the budget is full: reading further would be for nothing
            } else if (waited_for && !s.kept.contains(hash)) {
                log::warn("texture pack: {} is larger than the cache; the original is kept", file.string());
                s.files.erase(hash);
            }
        }
        if (waited_for) {
            s.asked.erase(hash);
        }
    }
    s.reading = false;
    s.idle.notify_all();
}

}  // namespace

void configure(const fs::path& pack, const fs::path& dump, Io io, Options options) {
    State& s = state();
    s.stop();
    const std::lock_guard guard(s.lock);
    s.io = io;
    s.options = options;
    s.files.clear();
    s.dumped.clear();
    s.kept.clear();
    s.urgent.clear();
    s.ahead.clear();
    s.asked.clear();
    s.kept_bytes = 0;
    s.replaced = 0;
    s.dump = dump;
    std::error_code e;
    std::vector<std::pair<std::uintmax_t, std::uint64_t>> by_size;
    if (!pack.empty() && fs::is_directory(pack, e)) {
        for (const auto& entry : fs::recursive_directory_iterator(pack, e)) {
            if (entry.is_regular_file(e)) {
                if (const auto hash = hash_of(entry.path())) {
                    if (s.files.emplace(*hash, entry.path()).second) {
                        by_size.emplace_back(entry.file_size(e), *hash);
                    }
                }
            }
        }
        log::info("texture pack {}: {} texture(s)", pack.string(), s.files.size());
    }
    if (!dump.empty()) {
        fs::create_directories(dump, e);
        log::info("textures dumped to {}", dump.string());
    }
    if (s.files.empty()) {
        return;
    }
    if (options.read_ahead) {
        std::sort(by_size.begin(), by_size.end());
        for (const auto& [size, hash] : by_size) {
            s.ahead.push_back(hash);
        }
    }
    s.reading = !s.ahead.empty();
    s.reader = std::thread(run_reader);
}

bool active() {
    State& s = state();
    const std::lock_guard guard(s.lock);
    return !s.files.empty() || !s.dump.empty();
}

std::uint64_t image_hash(const Rgba8Image& image) {
    std::uint64_t h = 1469598103934665603ull;
    const auto mix = [&](std::uint8_t byte) {
        h ^= byte;
        h *= 1099511628211ull;
    };
    for (const int side : {image.width, image.height}) {
        for (int i = 0; i < 4; ++i) {
            mix(static_cast<std::uint8_t>(static_cast<std::uint32_t>(side) >> (8 * i)));
        }
    }
    for (const std::uint8_t byte : image.pixels) {
        mix(byte);
    }
    return h;
}

std::string file_name(std::uint64_t hash) {
    return std::format("{:016x}.png", hash);
}

void dump(const Rgba8Image& image, std::uint64_t hash) {
    State& s = state();
    const std::lock_guard guard(s.lock);
    if (!s.dump.empty() && s.io.save != nullptr && s.dumped.insert(hash).second) {
        if (!s.io.save(s.dump / file_name(hash), image)) {
            log::warn("texture {} could not be dumped", file_name(hash));
        }
    }
}

Fetched fetch(std::uint64_t hash) {
    State& s = state();
    const std::lock_guard guard(s.lock);
    if (const auto found = s.kept.find(hash); found != s.kept.end()) {
        found->second.used = ++s.uses;
        ++s.replaced;
        return {found->second.picture, false, found->second.lowest_alpha};
    }
    if (!s.files.contains(hash)) {
        return {};
    }
    if (s.asked.insert(hash).second) {
        s.urgent.push_back(hash);
        s.reading = true;
        s.work.notify_all();
    }
    return {nullptr, true, 255};
}

void wait_idle() {
    State& s = state();
    std::unique_lock guard(s.lock);
    s.idle.wait(guard, [&] { return !s.reader.joinable() || (!s.reading && s.urgent.empty() && s.ahead.empty()); });
}

bool replace(Rgba8Image& image) {
    if (!active() || image.pixels.empty()) {
        return false;
    }
    const std::uint64_t hash = image_hash(image);
    dump(image, hash);
    State& s = state();
    const std::lock_guard guard(s.lock);
    std::shared_ptr<const Rgba8Image> picture;
    if (const auto kept = s.kept.find(hash); kept != s.kept.end()) {
        kept->second.used = ++s.uses;
        picture = kept->second.picture;
    } else if (const auto file = s.files.find(hash); file != s.files.end()) {
        picture = read(s.io, file->second);
        if (!picture) {
            s.files.erase(file);
        }
    }
    if (!picture) {
        return false;
    }
    image = *picture;
    ++s.replaced;
    return true;
}

unsigned replaced_count() {
    State& s = state();
    const std::lock_guard guard(s.lock);
    return s.replaced;
}

}  // namespace openrac::renderer::texture_pack

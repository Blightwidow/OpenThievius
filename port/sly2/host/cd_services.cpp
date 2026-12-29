// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of Sly 2's CD calls (cd_services.h says what is modelled).

#include "cd_services.h"

#include <memory>
#include <mutex>
#include <string>

#include "openrac/disc_reader.h"

namespace {

constexpr int kDiskTypePs2Dvd = 0x14;
constexpr int kErrorNone = 0;
constexpr int kErrorNoDisc = 0x31;
constexpr int kErrorPastTheEnd = 0x32;
constexpr int kDiskReady = 2;
constexpr int kDiskNotReady = 6;

std::mutex g_mutex;
std::unique_ptr<openrac::DiscReader> g_reader;  // the image reader shared with the other ports (runtime/disc_reader.cpp)
int g_error = kErrorNone;
std::uint64_t g_read_calls = 0, g_read_sectors = 0;
std::uint32_t g_last_lsn = 0;

}  // namespace

extern "C" {

int sly2_host_cd_open(const char* image_path) {
    auto reader = std::make_unique<openrac::DiscReader>();
    std::string reason;
    if (image_path == nullptr || !reader->open(image_path, &reason)) {
        return -1;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    g_reader = std::move(reader);
    g_error = kErrorNone;
    return 0;
}

void sly2_host_cd_close(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_reader.reset();
}

std::uint32_t sly2_host_cd_sector_count(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_reader ? g_reader->sectors() : 0;
}

std::uint64_t sly2_host_cd_reads(std::uint64_t* sectors, std::uint32_t* last_lsn) {
    std::lock_guard<std::mutex> lock(g_mutex);
    *sectors = g_read_sectors;
    *last_lsn = g_last_lsn;
    return g_read_calls;
}

int sly2_host_cd_find_file(const char* path, std::uint32_t* first_sector, std::uint32_t* byte_size) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_reader && g_reader->find_file(path, first_sector, byte_size);
}

int sly2_host_cd_read_sectors(std::uint32_t first_sector, std::uint32_t sectors, void* buffer) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_reader && g_reader->read(first_sector, sectors, static_cast<std::uint8_t*>(buffer));
}

int sceCdRead(std::uint32_t lsn, std::uint32_t sectors, void* buffer, const void*) {
    std::lock_guard<std::mutex> lock(g_mutex);
    ++g_read_calls;  // diagnostics: what the game asked for, failures included
    g_read_sectors += sectors;
    g_last_lsn = lsn;
    if (!g_reader) {
        g_error = kErrorNoDisc;
        return 0;
    }
    if (buffer == nullptr || static_cast<std::uint64_t>(lsn) + sectors > g_reader->sectors() ||
        !g_reader->read(lsn, sectors, static_cast<std::uint8_t*>(buffer))) {
        g_error = kErrorPastTheEnd;
        return 0;
    }
    g_error = kErrorNone;
    return 1;
}

int sceCdSync(int) { return 0; }

int sceCdGetError(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_error;
}

int sceCdBreak(void) { return 1; }
int sceCdMmode(int) { return 1; }

int sceCdGetDiskType(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_reader != nullptr ? kDiskTypePs2Dvd : -1;
}

int sceCdDiskReady(int) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_reader != nullptr ? kDiskReady : kDiskNotReady;
}

int sceCdGetReadPos(void) { return 0; }

int sceCdRead_14BC78(std::uint32_t lsn, std::uint32_t sectors, void* buffer, const void* read_mode) {
    return sceCdRead(lsn, sectors, buffer, read_mode);
}
int sceCdSync_14BD30(int mode) { return sceCdSync(mode); }
int sceCdSync_1327E0(int mode) { return sceCdSync(mode); }

}  // extern "C"

// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of Sly 2's CD calls (cd_services.h says what is modelled).

#include "cd_services.h"

#include <cstdio>
#include <cstring>
#include <mutex>

namespace {

constexpr std::uint64_t kCookedSector = 2048;
constexpr std::uint64_t kRawSector = 2352;
constexpr std::uint64_t kVolumeDescriptorSector = 16;
constexpr int kDiskTypePs2Dvd = 0x14;
constexpr int kErrorNone = 0;
constexpr int kErrorNoDisc = 0x31;
constexpr int kErrorPastTheEnd = 0x32;
constexpr int kDiskReady = 2;
constexpr int kDiskNotReady = 6;

struct Image {
    std::FILE* file = nullptr;
    bool raw = false;
    std::uint64_t data_offset = 0;  // from the start of a raw sector to its 2048 bytes of data
    std::uint64_t sectors = 0;
};

std::mutex g_mutex;
Image g_image;
int g_error = kErrorNone;

void close_locked() {
    if (g_image.file != nullptr) {
        std::fclose(g_image.file);
    }
    g_image = Image{};
}

bool read_at(std::FILE* file, std::uint64_t offset, void* buffer, std::size_t size) {
    return fseeko(file, static_cast<off_t>(offset), SEEK_SET) == 0 && std::fread(buffer, 1, size, file) == size;
}

}  // namespace

extern "C" {

int sly2_host_cd_open(const char* image_path) {
    if (image_path == nullptr) {
        return -1;
    }
    std::FILE* file = std::fopen(image_path, "rb");
    if (file == nullptr) {
        return -1;
    }
    fseeko(file, 0, SEEK_END);
    const std::uint64_t size = static_cast<std::uint64_t>(ftello(file));
    Image image;
    image.file = file;
    // A raw image is a whole number of 2352-byte sectors with the sync pattern at the start of sector 16; the mode byte
    // after it says where the data starts (Mode 1 at 16, Mode 2 at 24, after the subheader).
    static const unsigned char kSync[12] = {0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00};
    unsigned char header[16];
    if (size % kRawSector == 0 && size > (kVolumeDescriptorSector + 1) * kRawSector &&
        read_at(file, kVolumeDescriptorSector * kRawSector, header, sizeof header) && std::memcmp(header, kSync, 12) == 0) {
        image.raw = true;
        image.data_offset = header[15] == 2 ? 24 : 16;
        image.sectors = size / kRawSector;
    } else if (size % kCookedSector == 0 && size > (kVolumeDescriptorSector + 1) * kCookedSector) {
        image.sectors = size / kCookedSector;
    } else {
        std::fclose(file);
        return -1;
    }
    // Both kinds hold an ISO 9660 volume: its descriptor at sector 16 begins with 0x01 and "CD001".
    unsigned char descriptor[6];
    const std::uint64_t at = kVolumeDescriptorSector * (image.raw ? kRawSector : kCookedSector) + image.data_offset;
    if (!read_at(file, at, descriptor, sizeof descriptor) || descriptor[0] != 0x01 || std::memcmp(descriptor + 1, "CD001", 5) != 0) {
        std::fclose(file);
        return -1;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    close_locked();
    g_image = image;
    g_error = kErrorNone;
    return 0;
}

void sly2_host_cd_close(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    close_locked();
}

std::uint32_t sly2_host_cd_sector_count(void) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return static_cast<std::uint32_t>(g_image.sectors);
}

int sceCdRead(std::uint32_t lsn, std::uint32_t sectors, void* buffer, const void*) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (g_image.file == nullptr) {
        g_error = kErrorNoDisc;
        return 0;
    }
    if (buffer == nullptr || static_cast<std::uint64_t>(lsn) + sectors > g_image.sectors) {
        g_error = kErrorPastTheEnd;
        return 0;
    }
    unsigned char* out = static_cast<unsigned char*>(buffer);
    const std::uint64_t stride = g_image.raw ? kRawSector : kCookedSector;
    for (std::uint32_t index = 0; index < sectors; ++index) {
        if (!read_at(g_image.file, (static_cast<std::uint64_t>(lsn) + index) * stride + g_image.data_offset,
                     out + static_cast<std::size_t>(index) * kCookedSector, kCookedSector)) {
            g_error = kErrorPastTheEnd;
            return 0;
        }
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
    return g_image.file != nullptr ? kDiskTypePs2Dvd : -1;
}

int sceCdDiskReady(int) {
    std::lock_guard<std::mutex> lock(g_mutex);
    return g_image.file != nullptr ? kDiskReady : kDiskNotReady;
}

int sceCdGetReadPos(void) { return 0; }

int sceCdRead_14BC78(std::uint32_t lsn, std::uint32_t sectors, void* buffer, const void* read_mode) {
    return sceCdRead(lsn, sectors, buffer, read_mode);
}
int sceCdSync_14BD30(int mode) { return sceCdSync(mode); }
int sceCdSync_1327E0(int mode) { return sceCdSync(mode); }

}  // extern "C"

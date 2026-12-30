// SPDX-License-Identifier: AGPL-3.0-or-later
// Host versions of Sly 2's memory card calls (memcard_services.h says what is modelled).

#include "memcard_services.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <mutex>
#include <optional>
#include <string>
#include <vector>

namespace fs = std::filesystem;

namespace {

constexpr int kResultNoFormat = -2;
constexpr int kResultFull = -3;
constexpr int kResultNotFound = -4;
constexpr int kResultRefused = -5;
constexpr int kResultNotEmpty = -6;
constexpr int kResultTooManyOpen = -7;
constexpr int kBusy = 1;
constexpr int kStartError = -1;

// The command numbers the game's wrappers pass to FinishMemoryCardCall (src/memcard).
constexpr int kCommandGetInfo = 1;
constexpr int kCommandOpen = 2;
constexpr int kCommandClose = 3;
constexpr int kCommandRead = 5;
constexpr int kCommandWrite = 6;
constexpr int kCommandMkdir = 11;
constexpr int kCommandGetDir = 13;
constexpr int kCommandDelete = 15;
constexpr int kCommandFormat = 16;
constexpr int kCommandGetEntSpace = 18;

constexpr int kCardType = 2;
constexpr std::uintmax_t kClusterSize = 1024;
constexpr int kDefaultClusters = 8192;
constexpr std::size_t kMaxName = 31;
constexpr int kMaxOpenFiles = 3;
constexpr int kOpenRead = 1;
constexpr int kOpenWrite = 2;
constexpr int kOpenCreate = 0x200;
constexpr int kOpenTruncate = 0x400;

constexpr std::size_t kEntrySize = 0x40;
constexpr std::uint16_t kFileAttributes = 0x8497;       // readable, writable, executable, closed, file
constexpr std::uint16_t kDirectoryAttributes = 0x8427;  // readable, writable, executable, directory
constexpr const char* kMarker = ".sly2-memory-card";

struct Card {
    bool present = false;
    bool formatted = false;
    fs::path root;
};

struct Handle {
    bool used = false;
    int mode = 0;
    fs::path path;
    fs::path written;  // where the bytes go: a writer has a copy beside the card, which takes the file's place when it closes
    std::FILE* file = nullptr;
};

struct Pending {
    bool valid = false;
    int command = 0;
    int result = 0;
};

struct Entry {
    std::string name;
    bool directory = false;
    std::uintmax_t size = 0;
    std::time_t modified = 0;
};

struct Listing {
    bool valid = false;
    int port = 0;
    int slot = 0;
    std::vector<Entry> entries;
    std::size_t next = 0;
};

std::mutex g_mutex;
std::array<std::array<Card, 2>, 2> g_cards;
std::array<Handle, kMaxOpenFiles> g_handles;
Pending g_pending;
Listing g_listing;
int g_capacity = kDefaultClusters;

Card* card_at(int port, int slot) {
    if (port < 0 || port > 1 || slot < 0 || slot > 1) {
        return nullptr;
    }
    return &g_cards[port][slot];
}

// Starts a command: it finishes at once, its result waits for sceMcSync. Returns the start status.
int finish(int command, int result) {
    if (g_pending.valid) {
        return kBusy;
    }
    g_pending = {true, command, result};
    return 0;
}

// The host path of a card path, or nothing when the path leaves the card. The components are checked one by one.
std::optional<fs::path> resolve(const Card& card, const char* path) {
    if (path == nullptr) {
        return std::nullopt;
    }
    fs::path resolved = card.root;
    std::string text(path);
    std::size_t start = 0;
    while (start <= text.size()) {
        const std::size_t end = text.find('/', start);
        const std::string part = text.substr(start, end == std::string::npos ? std::string::npos : end - start);
        if (!part.empty()) {
            if (part == "." || part == ".." || part.size() > kMaxName || part == kMarker) {
                return std::nullopt;
            }
            resolved /= part;
        }
        if (end == std::string::npos) {
            break;
        }
        start = end + 1;
    }
    return resolved;
}

std::uintmax_t clusters_of(std::uintmax_t size) { return std::max<std::uintmax_t>(1, (size + kClusterSize - 1) / kClusterSize); }

std::uintmax_t used_clusters(const fs::path& root) {
    std::uintmax_t used = 0;
    std::error_code error;
    for (fs::recursive_directory_iterator it(root, error), end; !error && it != end; it.increment(error)) {
        if (it->path().filename() == kMarker) {
            continue;
        }
        used += it->is_directory(error) ? 1 : clusters_of(it->file_size(error));
    }
    return used;
}

std::uintmax_t free_clusters(const Card& card) {
    const std::uintmax_t used = used_clusters(card.root);
    return used >= static_cast<std::uintmax_t>(g_capacity) ? 0 : static_cast<std::uintmax_t>(g_capacity) - used;
}

// `CARD.pending/name` or `CARD.previous/name`, beside the card and so out of the game's sight.
fs::path beside_card(const Card& card, const fs::path& file, const char* extension) {
    fs::path folder = card.root;
    folder += extension;
    return folder / fs::relative(file, card.root);
}

bool copy_for_writing(const fs::path& from, const fs::path& to, bool with_contents) {
    std::error_code error;
    fs::create_directories(to.parent_path(), error);
    if (with_contents) {
        return fs::copy_file(from, to, fs::copy_options::overwrite_existing, error);
    }
    std::FILE* empty = std::fopen(to.string().c_str(), "wb");
    return empty != nullptr && std::fclose(empty) == 0;
}

const Card* card_of(const fs::path& file) {
    for (const auto& ports : g_cards) {
        for (const Card& card : ports) {
            const auto [end_of_root, rest] = std::mismatch(card.root.begin(), card.root.end(), file.begin(), file.end());
            if (card.present && end_of_root == card.root.end()) {
                return &card;
            }
        }
    }
    return nullptr;
}

// Puts what was written in the file's place in one step, so a program that dies while saving leaves the last save whole, and keeps
// that one as the previous. False when the disk refuses.
bool put_in_place(const Handle& handle) {
    const Card* card = card_of(handle.path);
    if (card == nullptr) {
        return false;
    }
    std::error_code error;
    if (fs::file_size(handle.path, error) > 0) {
        copy_for_writing(handle.path, beside_card(*card, handle.path, ".previous"), true);
    }
    fs::rename(handle.written, handle.path, error);
    return !error;
}

void close_all_handles() {
    for (Handle& handle : g_handles) {
        if (handle.used && handle.file != nullptr) {
            std::fclose(handle.file);
        }
        handle = Handle{};
    }
}

bool glob_matches(const char* pattern, const char* name) {
    if (*pattern == '\0') {
        return *name == '\0';
    }
    if (*pattern == '*') {
        return glob_matches(pattern + 1, name) || (*name != '\0' && glob_matches(pattern, name + 1));
    }
    if (*name == '\0') {
        return false;
    }
    return (*pattern == '?' || *pattern == *name) && glob_matches(pattern + 1, name + 1);
}

std::time_t modified_time(const fs::path& path) {
    std::error_code error;
    const auto stamp = fs::last_write_time(path, error);
    if (error) {
        return 0;
    }
    const auto system_time = std::chrono::time_point_cast<std::chrono::system_clock::duration>(
        stamp - fs::file_time_type::clock::now() + std::chrono::system_clock::now());
    return std::chrono::system_clock::to_time_t(system_time);
}

void write_time(std::uint8_t* entry, std::size_t offset, std::time_t stamp) {
    std::tm parts{};
    localtime_r(&stamp, &parts);
    const std::uint16_t year = static_cast<std::uint16_t>(parts.tm_year + 1900);
    entry[offset + 0] = static_cast<std::uint8_t>(parts.tm_sec);
    entry[offset + 1] = static_cast<std::uint8_t>(parts.tm_min);
    entry[offset + 2] = static_cast<std::uint8_t>(parts.tm_hour);
    entry[offset + 3] = static_cast<std::uint8_t>(parts.tm_mday);
    entry[offset + 4] = static_cast<std::uint8_t>(parts.tm_mon + 1);
    entry[offset + 5] = static_cast<std::uint8_t>(year & 0xFF);
    entry[offset + 6] = static_cast<std::uint8_t>(year >> 8);
}

void write_entry(std::uint8_t* entry, const Entry& source) {
    std::memset(entry, 0, kEntrySize);
    write_time(entry, 1, source.modified);
    write_time(entry, 9, source.modified);
    const std::int32_t size = static_cast<std::int32_t>(source.size);
    std::memcpy(entry + 0x10, &size, 4);
    const std::uint16_t attributes = source.directory ? kDirectoryAttributes : kFileAttributes;
    std::memcpy(entry + 0x14, &attributes, 2);
    std::strncpy(reinterpret_cast<char*>(entry + 0x20), source.name.c_str(), kMaxName);
}

// Lists the entries a pattern matches: directories before the last component exact, the last one a glob.
// Returns the result code when the listing cannot be made.
int list(const Card& card, const char* pattern, std::vector<Entry>& entries) {
    if (pattern == nullptr) {
        return kResultNotFound;
    }
    std::vector<std::string> parts;
    std::string text(pattern);
    std::size_t start = 0;
    while (start <= text.size()) {
        const std::size_t end = text.find('/', start);
        const std::string part = text.substr(start, end == std::string::npos ? std::string::npos : end - start);
        if (!part.empty()) {
            parts.push_back(part);
        }
        if (end == std::string::npos) {
            break;
        }
        start = end + 1;
    }
    if (parts.empty()) {
        return kResultNotFound;
    }
    const std::string glob = parts.back();
    parts.pop_back();
    fs::path directory = card.root;
    for (const std::string& part : parts) {
        if (part == "." || part == ".." || part.size() > kMaxName) {
            return kResultNotFound;
        }
        directory /= part;
    }
    std::error_code error;
    if (!fs::is_directory(directory, error)) {
        return kResultNotFound;
    }
    if (!parts.empty()) {
        for (const char* dots : {".", ".."}) {
            if (glob_matches(glob.c_str(), dots)) {
                entries.push_back({dots, true, 0, modified_time(directory)});
            }
        }
    }
    std::vector<Entry> found;
    for (fs::directory_iterator it(directory, error), end; !error && it != end; it.increment(error)) {
        const std::string name = it->path().filename().string();
        if (name == kMarker || name.size() > kMaxName || !glob_matches(glob.c_str(), name.c_str())) {
            continue;
        }
        const bool is_directory = it->is_directory(error);
        found.push_back({name, is_directory, is_directory ? 0 : it->file_size(error), modified_time(it->path())});
    }
    std::sort(found.begin(), found.end(), [](const Entry& a, const Entry& b) { return a.name < b.name; });
    entries.insert(entries.end(), found.begin(), found.end());
    return 0;
}

}  // namespace

extern "C" {

int sly2_host_memcard_insert(int port, int slot, const char* directory, int formatted) {
    Card* card = card_at(port, slot);
    if (card == nullptr || directory == nullptr) {
        return -1;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    std::error_code error;
    const fs::path root(directory);
    if (fs::exists(root, error)) {
        const bool marked = fs::exists(root / kMarker, error);
        if (!marked && !fs::is_empty(root, error)) {
            return -1;  // an ordinary directory with files in it is not adopted
        }
    } else if (!fs::create_directories(root, error)) {
        return -1;
    }
    std::FILE* marker = std::fopen((root / kMarker).string().c_str(), "ab");
    if (marker != nullptr) {
        std::fclose(marker);
    }
    close_all_handles();
    card->present = true;
    card->formatted = formatted != 0;
    card->root = root;
    g_listing = Listing{};
    return 0;
}

void sly2_host_memcard_remove(int port, int slot) {
    Card* card = card_at(port, slot);
    if (card == nullptr) {
        return;
    }
    std::lock_guard<std::mutex> lock(g_mutex);
    close_all_handles();
    *card = Card{};
    g_listing = Listing{};
}

void sly2_host_memcard_set_capacity(int clusters) {
    std::lock_guard<std::mutex> lock(g_mutex);
    g_capacity = clusters;
}

int sceMcGetInfo(int port, int slot, int* type, int* free_count, int* formatted) {
    std::lock_guard<std::mutex> lock(g_mutex);
    Card* card = card_at(port, slot);
    if (card == nullptr) {
        return kStartError;
    }
    if (!card->present) {
        return finish(kCommandGetInfo, kResultRefused);  // no card: the game takes it as no usable card
    }
    if (type != nullptr) {
        *type = kCardType;
    }
    if (free_count != nullptr) {
        *free_count = card->formatted ? static_cast<int>(free_clusters(*card)) : 0;
    }
    if (formatted != nullptr) {
        *formatted = card->formatted ? 1 : 0;
    }
    return finish(kCommandGetInfo, card->formatted ? 0 : kResultNoFormat);
}

int sceMcOpen(int port, int slot, const char* path, int mode) {
    std::lock_guard<std::mutex> lock(g_mutex);
    Card* card = card_at(port, slot);
    if (card == nullptr) {
        return kStartError;
    }
    if (!card->present) {
        return finish(kCommandOpen, kResultRefused);
    }
    if (!card->formatted) {
        return finish(kCommandOpen, kResultNoFormat);
    }
    const std::optional<fs::path> target = resolve(*card, path);
    if (!target) {
        return finish(kCommandOpen, kResultNotFound);
    }
    int index = -1;
    for (int i = 0; i < kMaxOpenFiles; ++i) {
        if (!g_handles[i].used) {
            index = i;
            break;
        }
    }
    if (index < 0) {
        return finish(kCommandOpen, kResultTooManyOpen);
    }
    std::error_code error;
    const bool exists = fs::exists(*target, error);
    if (exists && fs::is_directory(*target, error)) {
        return finish(kCommandOpen, kResultRefused);
    }
    if (!exists) {
        if (!(mode & kOpenCreate)) {
            return finish(kCommandOpen, kResultNotFound);
        }
        if (!fs::is_directory(target->parent_path(), error)) {
            return finish(kCommandOpen, kResultNotFound);
        }
        if (free_clusters(*card) < 1) {
            return finish(kCommandOpen, kResultFull);
        }
    }
    const int access = mode & (kOpenRead | kOpenWrite);
    const bool writing = (access & kOpenWrite) != 0;
    if (!exists) {
        std::FILE* created = std::fopen(target->string().c_str(), "wb");
        if (created == nullptr) {
            return finish(kCommandOpen, kResultRefused);
        }
        std::fclose(created);
    }
    const fs::path written = writing ? beside_card(*card, *target, ".pending") : *target;
    if (writing && !copy_for_writing(*target, written, !(mode & kOpenTruncate))) {
        return finish(kCommandOpen, kResultRefused);
    }
    std::FILE* file = std::fopen(written.string().c_str(), writing ? "r+b" : "rb");
    if (file == nullptr) {
        return finish(kCommandOpen, kResultRefused);
    }
    g_handles[index] = {true, access == 0 ? kOpenRead : access, *target, written, file};
    return finish(kCommandOpen, index);
}

int sceMcClose(int fd) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (fd < 0 || fd >= kMaxOpenFiles || !g_handles[fd].used) {
        return finish(kCommandClose, kResultNotFound);
    }
    const Handle handle = g_handles[fd];
    g_handles[fd] = Handle{};
    const bool closed = std::fclose(handle.file) == 0;
    const bool saved = !(handle.mode & kOpenWrite) || (closed && put_in_place(handle));
    return finish(kCommandClose, saved ? 0 : kResultRefused);
}

int sceMcRead(int fd, void* buffer, int size) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (fd < 0 || fd >= kMaxOpenFiles || !g_handles[fd].used || buffer == nullptr || size < 0) {
        return finish(kCommandRead, kResultNotFound);
    }
    if (!(g_handles[fd].mode & kOpenRead)) {
        return finish(kCommandRead, kResultRefused);
    }
    return finish(kCommandRead, static_cast<int>(std::fread(buffer, 1, static_cast<std::size_t>(size), g_handles[fd].file)));
}

int sceMcWrite(int fd, const void* buffer, int size) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (fd < 0 || fd >= kMaxOpenFiles || !g_handles[fd].used || buffer == nullptr || size < 0) {
        return finish(kCommandWrite, kResultNotFound);
    }
    Handle& handle = g_handles[fd];
    if (!(handle.mode & kOpenWrite)) {
        return finish(kCommandWrite, kResultRefused);
    }
    const Card* owner = card_of(handle.path);
    if (owner == nullptr) {
        return finish(kCommandWrite, kResultNotFound);
    }
    const long position = std::ftell(handle.file);
    std::error_code error;
    const std::uintmax_t old_size = fs::file_size(handle.path, error);  // what the card's space already counts
    const std::uintmax_t new_size = std::max<std::uintmax_t>(old_size, static_cast<std::uintmax_t>(position) + static_cast<std::uintmax_t>(size));
    const std::uintmax_t growth = clusters_of(new_size) - clusters_of(old_size);
    if (growth > free_clusters(*owner)) {
        return finish(kCommandWrite, kResultFull);
    }
    const std::size_t written = std::fwrite(buffer, 1, static_cast<std::size_t>(size), handle.file);
    std::fflush(handle.file);
    return finish(kCommandWrite, static_cast<int>(written));
}

int sceMcMkdir(int port, int slot, const char* path) {
    std::lock_guard<std::mutex> lock(g_mutex);
    Card* card = card_at(port, slot);
    if (card == nullptr) {
        return kStartError;
    }
    if (!card->present) {
        return finish(kCommandMkdir, kResultRefused);
    }
    if (!card->formatted) {
        return finish(kCommandMkdir, kResultNoFormat);
    }
    const std::optional<fs::path> target = resolve(*card, path);
    std::error_code error;
    if (!target || fs::exists(*target, error) || !fs::is_directory(target->parent_path(), error)) {
        return finish(kCommandMkdir, kResultNotFound);  // already there, or no parent: the game takes the first as success
    }
    if (free_clusters(*card) < 1) {
        return finish(kCommandMkdir, kResultFull);
    }
    return finish(kCommandMkdir, fs::create_directory(*target, error) ? 0 : kResultRefused);
}

// How many files a directory takes before it grows by a cluster. A folder of the host never grows, so there is always room for one.
int sceMcGetEntSpace(int port, int slot, const char* path) {
    std::lock_guard<std::mutex> lock(g_mutex);
    Card* card = card_at(port, slot);
    if (card == nullptr) {
        return kStartError;
    }
    if (!card->present) {
        return finish(kCommandGetEntSpace, kResultRefused);
    }
    if (!card->formatted) {
        return finish(kCommandGetEntSpace, kResultNoFormat);
    }
    const std::optional<fs::path> target = resolve(*card, path);
    std::error_code error;
    if (!target || !fs::is_directory(*target, error)) {
        return finish(kCommandGetEntSpace, kResultNotFound);
    }
    return finish(kCommandGetEntSpace, 1);
}

int sceMcDelete(int port, int slot, const char* path) {
    std::lock_guard<std::mutex> lock(g_mutex);
    Card* card = card_at(port, slot);
    if (card == nullptr) {
        return kStartError;
    }
    if (!card->present) {
        return finish(kCommandDelete, kResultRefused);
    }
    if (!card->formatted) {
        return finish(kCommandDelete, kResultNoFormat);
    }
    const std::optional<fs::path> target = resolve(*card, path);
    std::error_code error;
    if (!target || !fs::exists(*target, error) || *target == card->root) {
        return finish(kCommandDelete, kResultNotFound);
    }
    if (fs::is_directory(*target, error) && !fs::is_empty(*target, error)) {
        return finish(kCommandDelete, kResultNotEmpty);
    }
    return finish(kCommandDelete, fs::remove(*target, error) ? 0 : kResultRefused);
}

int sceMcFormat(int port, int slot) {
    std::lock_guard<std::mutex> lock(g_mutex);
    Card* card = card_at(port, slot);
    if (card == nullptr) {
        return kStartError;
    }
    if (!card->present) {
        return finish(kCommandFormat, kResultRefused);
    }
    close_all_handles();
    std::error_code error;
    for (fs::directory_iterator it(card->root, error), end; !error && it != end; it.increment(error)) {
        if (it->path().filename() != kMarker) {
            fs::remove_all(it->path(), error);
        }
    }
    card->formatted = true;
    g_listing = Listing{};
    return finish(kCommandFormat, 0);
}

int sceMcGetDir(int port, int slot, const char* pattern, int mode, int max_entries, void* table) {
    std::lock_guard<std::mutex> lock(g_mutex);
    Card* card = card_at(port, slot);
    if (card == nullptr) {
        return kStartError;
    }
    if (!card->present) {
        return finish(kCommandGetDir, kResultRefused);
    }
    if (!card->formatted) {
        return finish(kCommandGetDir, kResultNoFormat);
    }
    if (mode == 0 || !g_listing.valid || g_listing.port != port || g_listing.slot != slot) {
        g_listing = Listing{};
        g_listing.port = port;
        g_listing.slot = slot;
        const int status = list(*card, pattern, g_listing.entries);
        if (status != 0) {
            return finish(kCommandGetDir, status);
        }
        g_listing.valid = true;
    }
    if (table == nullptr || max_entries < 0) {
        return finish(kCommandGetDir, static_cast<int>(g_listing.entries.size() - g_listing.next));
    }
    int count = 0;
    std::uint8_t* out = static_cast<std::uint8_t*>(table);
    while (count < max_entries && g_listing.next < g_listing.entries.size()) {
        write_entry(out + static_cast<std::size_t>(count) * kEntrySize, g_listing.entries[g_listing.next]);
        ++g_listing.next;
        ++count;
    }
    return finish(kCommandGetDir, count);
}

int sceMcInit(void) { return 0; }

int sceMcSync(int, int* command, int* result) {
    std::lock_guard<std::mutex> lock(g_mutex);
    if (!g_pending.valid) {
        return -1;
    }
    if (command != nullptr) {
        *command = g_pending.command;
    }
    if (result != nullptr) {
        *result = g_pending.result;
    }
    g_pending = Pending{};
    return 1;
}

}  // extern "C"

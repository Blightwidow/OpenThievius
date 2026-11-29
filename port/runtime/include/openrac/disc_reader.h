/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Reads logical 2048-byte sectors and ISO 9660 files from a disc image on the host (a cooked ISO, or a raw 2352-byte BIN,
   with or without the 150-sector pregap). No game state and no guest memory: any game's port can use it. */
#ifndef OPENRAC_DISC_READER_H
#define OPENRAC_DISC_READER_H

#include <cstdint>
#include <functional>
#include <memory>
#include <string>

namespace openrac {

class DiscReader {
public:
    /* Tried before the image on each read: true means it filled the output itself. */
    using ReadOverride = std::function<bool(uint32_t first_sector, uint32_t count, uint8_t* output)>;

    DiscReader();
    ~DiscReader();
    DiscReader(const DiscReader&) = delete;
    DiscReader& operator=(const DiscReader&) = delete;

    /* Opens an image holding an ISO 9660 volume. A failed open leaves an image already open as it was. */
    bool open(const char* path, std::string* reason);
    bool find_file(const char* path, uint32_t* first_sector, uint32_t* byte_size);
    bool read(uint32_t first_sector, uint32_t count, uint8_t* output);
    uint32_t sectors() const;
    void set_read_override(ReadOverride read_override);

private:
    class Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace openrac

#endif

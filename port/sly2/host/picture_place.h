// SPDX-License-Identifier: AGPL-3.0-or-later
// Where the game's picture goes in a window: as large as fits at the television's shape, in the middle, with black beside or above it.
#pragma once

namespace sly2::host {

constexpr int kPictureShapeAcross = 4, kPictureShapeDown = 3;  // the game's 512 columns and 224 lines are shown at this shape

struct PicturePlace {
    int left = 0, bottom = 0, right = 0, top = 0;
};

constexpr PicturePlace place_picture(int width, int height) {
    int across = width, down = height;
    if (width * kPictureShapeDown > height * kPictureShapeAcross) across = height * kPictureShapeAcross / kPictureShapeDown;
    else down = width * kPictureShapeDown / kPictureShapeAcross;
    const int left = (width - across) / 2, bottom = (height - down) / 2;
    return {left, bottom, left + across, bottom + down};
}

}  // namespace sly2::host

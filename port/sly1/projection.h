// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

namespace sly1 {
inline constexpr float field_to_clip_x = 4096.0f / 640.0f;
inline constexpr float field_to_clip_y = 4096.0f / 224.0f;

// UpdateCameraProjection already includes the field dimensions. Cancel
// those factors once. OpenGL's viewport maps NDC to the full output height.
inline constexpr void field_to_clip(float (&matrix)[16], float x_scale = 1.0f,
                                    float y_scale = 1.0f, bool flip_y = true) {
    for (unsigned column = 0; column < 4; ++column) {
        matrix[column * 4] *= field_to_clip_x * x_scale;
        matrix[column * 4 + 1] *= field_to_clip_y * (flip_y ? -y_scale : y_scale);
    }
}
} // namespace sly1

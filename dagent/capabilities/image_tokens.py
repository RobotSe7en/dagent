"""Versioned estimates of actual request images, checked 2026-11-30.

The envelope covers Qwen 3.8, GLM 5.3 Flash, Kimi K3.1 Pro, Mistral Large 4,
InternVL 3.5 and Gemma 4 defaults. It is not a universal token upper bound.
"""

from math import ceil

from dagent.schemas.images import ImageTokenEstimate, ImageTokenRule


def estimate_image_tokens(width: int, height: int, rule: ImageTokenRule | None = None) -> ImageTokenEstimate:
    if width <= 0 or height <= 0:
        raise ValueError("Image dimensions must be positive.")
    if rule is not None:
        if rule.kind == "fixed":
            tokens = rule.tokens
        else:
            cols, rows = ceil(width / rule.patch_width), ceil(height / rule.patch_height)
            patches = cols * rows
            if rule.max_patches is not None:
                patches = min(patches, rule.max_patches)
            tokens = max(rule.min_tokens, ceil(rule.base_tokens + patches * rule.tokens_per_patch
                                               + rows * rule.row_tokens))
        return ImageTokenEstimate(tokens=tokens, rule_id=rule.id, rule_version=rule.version)
    cols, rows = ceil(width / 28), ceil(height / 28)
    grid = rows * (cols + 1) + 2
    best, distance = (1, 1), float("inf")
    candidates = sorted(((a, b) for a in range(1, 13) for b in range(1, 13) if a * b <= 12),
                        key=lambda pair: (pair[0] * pair[1], *pair))
    for a, b in candidates:
        difference = abs(width / height - a / b)
        if difference < distance or (difference == distance and width * height > 0.5 * 448**2 * a * b):
            best, distance = (a, b), difference
    blocks = best[0] * best[1]
    tiles = 256 * (blocks + int(blocks > 1))
    return ImageTokenEstimate(tokens=max(grid, tiles, 1120) + 64,
        rule_id="open_vision_envelope", rule_version="1", grid_tokens=grid,
        tile_tokens=tiles, fixed_tokens=1120, overhead_tokens=64)

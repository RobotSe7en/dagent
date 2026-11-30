"""Image admission, deterministic transformation, and request evidence contracts."""

from __future__ import annotations

import base64
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from dagent.schemas.content import ContentReference


class _ImageModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ImageNormalizationPolicy(_ImageModel):
    max_pixels: int = Field(default=16_777_216, gt=0)
    max_dimension: int = Field(default=16_384, gt=0)
    max_bytes: int = Field(default=64 * 1024 * 1024, gt=0)


class ImageRequestPolicy(_ImageModel):
    max_pixels: int = Field(default=4_194_304, gt=0)
    max_dimension: int = Field(default=8192, gt=0)
    max_width: int | None = Field(default=None, gt=0)
    max_height: int | None = Field(default=None, gt=0)
    max_bytes: int = Field(default=8 * 1024 * 1024, gt=0)
    media_types: tuple[Literal["image/png", "image/jpeg", "image/webp"], ...] = ("image/png", "image/jpeg")
    jpeg_qualities: tuple[int, ...] = (90, 85, 75)
    alpha_background: tuple[int, int, int] | None = None
    detail: str | None = None

    @model_validator(mode="after")
    def validate_encoding(self):
        if not self.media_types or len(set(self.media_types)) != len(self.media_types):
            raise ValueError("media_types must be nonempty and unique.")
        if (not self.jpeg_qualities or any(not 1 <= q <= 100 for q in self.jpeg_qualities)
                or tuple(sorted(set(self.jpeg_qualities), reverse=True)) != self.jpeg_qualities):
            raise ValueError("jpeg_qualities must be unique, decreasing integers in [1, 100].")
        if self.alpha_background is not None and any(not 0 <= c <= 255 for c in self.alpha_background):
            raise ValueError("alpha_background must contain RGB bytes.")
        return self


class ImageTokenRule(_ImageModel):
    """Explicit model rule; grid dimensions are effective pixels per LLM token."""

    kind: Literal["fixed", "grid"]
    id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    tokens: int = Field(default=0, ge=0)
    patch_width: int = Field(default=28, gt=0)
    patch_height: int = Field(default=28, gt=0)
    tokens_per_patch: float = Field(default=1, gt=0, allow_inf_nan=False)
    base_tokens: int = Field(default=0, ge=0)
    row_tokens: int = Field(default=0, ge=0)
    min_tokens: int = Field(default=0, ge=0)
    max_patches: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_fixed(self):
        if self.kind == "fixed" and self.tokens < 1:
            raise ValueError("A fixed image rule requires positive tokens.")
        return self


class ImageModelPolicy(_ImageModel):
    request: ImageRequestPolicy = Field(default_factory=ImageRequestPolicy)
    token_rule: ImageTokenRule | None = None


class ImageInputPolicy(_ImageModel):
    max_image_bytes: int = Field(default=20 * 1024 * 1024, gt=0)
    max_image_pixels: int = Field(default=40_000_000, gt=0)
    max_image_dimension: int = Field(default=65_535, gt=0)
    max_images_per_request: int = Field(default=16, gt=0)
    max_total_image_bytes: int = Field(default=100 * 1024 * 1024, gt=0)
    normalization: ImageNormalizationPolicy = Field(default_factory=ImageNormalizationPolicy)
    request_defaults: ImageRequestPolicy = Field(default_factory=ImageRequestPolicy)
    max_transform_concurrency: int = Field(default=2, ge=1, le=8)


class ImageData(_ImageModel):
    type: Literal["image_data"] = "image_data"
    data: str
    media_type: str | None = None

    @classmethod
    def from_bytes(cls, data: bytes, *, media_type: str | None = None) -> ImageData:
        return cls(data=base64.b64encode(data).decode("ascii"), media_type=media_type)


class ImageBlobReference(_ImageModel):
    reference: ContentReference
    width: int = Field(gt=0)
    height: int = Field(gt=0)

    @model_validator(mode="after")
    def validate_image(self):
        if self.reference.sha256 is None:
            raise ValueError("Image snapshots require a SHA-256 digest.")
        if self.reference.media_type not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            raise ValueError("Unsupported image snapshot media type.")
        return self


class ImageReference(ImageBlobReference):
    """Normalized bytes and immutable source. Missing source imports v5 only."""

    type: Literal["image"] = "image"
    source: ImageBlobReference | None = None
    normalization_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_serializer(mode="wrap")
    def serialize_source(self, serializer):
        payload = serializer(self)
        for name in ("source", "normalization_fingerprint"):
            if getattr(self, name) is None:
                payload.pop(name, None)
        return payload


class ImageTokenEstimate(_ImageModel):
    tokens: int = Field(ge=0)
    rule_id: str
    rule_version: str
    precision: Literal["estimated"] = "estimated"
    grid_tokens: int | None = None
    tile_tokens: int | None = None
    fixed_tokens: int | None = None
    overhead_tokens: int = 0


class ImageVariant(_ImageModel):
    source: ImageReference
    image: ImageBlobReference
    key: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    detail: str | None = None


class ModelImageOccurrence(_ImageModel):
    source_id: str
    index: int = Field(ge=0)
    call_id: str | None = None
    variant: ImageVariant
    estimate: ImageTokenEstimate


class ModelImageManifest(_ImageModel):
    schema_version: Literal[1] = 1
    type: Literal["dagent_model_images"] = "dagent_model_images"
    model: str
    protocol: Literal["chat_completions", "responses"]
    purpose: Literal["generation", "compaction"]
    request_fingerprint: str
    images: tuple[ModelImageOccurrence, ...]


class ImageBudgetAssessment(_ImageModel):
    request_fingerprint: str
    image_fingerprint: str
    provider_identity: int
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(gt=0)
    context_window_tokens: int = Field(gt=0)
    precision: Literal["exact", "estimated"]
    source: str
    safety_margin: float = Field(ge=0, le=1)


__all__ = ["ImageData", "ImageInputPolicy", "ImageNormalizationPolicy", "ImageRequestPolicy",
           "ImageModelPolicy", "ImageTokenRule", "ImageReference", "ImageBlobReference",
           "ImageTokenEstimate", "ImageVariant", "ModelImageManifest", "ImageBudgetAssessment"]

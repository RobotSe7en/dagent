"""Image decoding and validation shared by model inputs and capability results."""

from __future__ import annotations

from io import BytesIO
from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Iterator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dagent.result import RunResult

from PIL import Image, UnidentifiedImageError

from dagent.schemas.images import ImageInputPolicy, ImageModelPolicy


class ImageInputError(ValueError):
    """An explicit visual input is invalid or cannot be recovered."""

    result: RunResult | None = None


class ImageDecodeError(ImageInputError):
    """Invalid encoded image or unsupported raster."""


class ImageSnapshotError(ImageInputError):
    """A referenced immutable object is unavailable or has changed."""


class ImageRequestLimitExceeded(ImageInputError):
    """A visual input cannot meet its admission or request constraints."""


class ImageCheckpointUpgradeRequired(RuntimeError):
    """Old visual review checkpoints cannot be resumed by the new pipeline."""


_MEDIA_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}


def inspect_image(data: bytes, policy: ImageInputPolicy, media_type: str | None = None) -> tuple[str, int, int]:
    if not data or len(data) > policy.max_image_bytes:
        raise ImageInputError("Image is empty or exceeds max_image_bytes.")
    try:
        with Image.open(BytesIO(data), formats=list(_MEDIA_TYPES)) as image:
            actual = _MEDIA_TYPES[image.format]
            width, height = image.size
            if max(width, height) > policy.max_image_dimension:
                raise ImageRequestLimitExceeded("Image exceeds max_image_dimension.")
            if width * height > policy.max_image_pixels:
                raise ImageRequestLimitExceeded("Image exceeds max_image_pixels.")
            if getattr(image, "is_animated", False):
                raise ImageInputError("Animated images are not supported.")
            if media_type is not None and media_type != actual:
                raise ImageInputError(f"Image media type {media_type!r} does not match {actual!r}.")
            image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ImageDecodeError(f"Cannot decode image: {exc}") from exc
    return actual, width, height


_POLICY: ContextVar[ImageInputPolicy | None] = ContextVar("dagent_image_policy", default=None)


def configured_image_policy() -> ImageInputPolicy | None:
    return _POLICY.get()


def current_image_policy() -> ImageInputPolicy:
    return _POLICY.get() or ImageInputPolicy()


def image_limit_reason(image_count: int, total_image_bytes: int) -> str | None:
    """Check aggregate request limits independently of single-image validity."""

    policy = current_image_policy()
    if image_count > policy.max_images_per_request:
        return "Request exceeds max_images_per_request."
    if total_image_bytes > policy.max_total_image_bytes:
        return "Request exceeds max_total_image_bytes."
    return None


@contextmanager
def image_policy_context(policy: ImageInputPolicy | None) -> Iterator[None]:
    token = _POLICY.set(policy)
    try:
        yield
    finally:
        _POLICY.reset(token)

_MODEL_POLICY: ContextVar[ImageModelPolicy | None] = ContextVar("dagent_image_model_policy", default=None)
_FROZEN_MODEL_POLICY: ContextVar[tuple[ImageModelPolicy | None] | None] = ContextVar(
    "dagent_frozen_image_model_policy", default=None)


def effective_image_model_policy(policy: ImageModelPolicy | None) -> ImageModelPolicy | None:
    frozen = _FROZEN_MODEL_POLICY.get()
    return frozen[0] if frozen is not None else policy


@contextmanager
def frozen_image_model_policy_context(policy: ImageModelPolicy | None):
    token = _FROZEN_MODEL_POLICY.set((policy,))
    try:
        yield
    finally:
        _FROZEN_MODEL_POLICY.reset(token)


def current_image_model_policy() -> ImageModelPolicy:
    return _MODEL_POLICY.get() or ImageModelPolicy(request=current_image_policy().request_defaults)


@contextmanager
def image_model_policy_context(policy: ImageModelPolicy | None, estimator=None) -> Iterator[None]:
    token = _MODEL_POLICY.set(effective_image_model_policy(policy))
    estimator_token = _ESTIMATOR.set(estimator)
    try:
        yield
    finally:
        _MODEL_POLICY.reset(token)
        _ESTIMATOR.reset(estimator_token)

_ESTIMATOR: ContextVar[object] = ContextVar("dagent_image_token_estimator", default=None)


def current_image_token_estimator():
    return _ESTIMATOR.get()

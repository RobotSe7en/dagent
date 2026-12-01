"""Content-addressed raster storage and deterministic, bounded transformations."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore, Lock
from weakref import WeakValueDictionary

from PIL import Image, ImageCms, ImageOps, features, __version__ as pillow_version
from pydantic import BaseModel, ConfigDict, ValidationError

from dagent.capabilities.images import (
    ImageDecodeError, ImageRequestLimitExceeded, ImageSnapshotError,
    current_image_policy, inspect_image,
)
from dagent.capabilities.tools.runtime_paths import RuntimePaths
from dagent.schemas.content import ContentReference
from dagent.schemas.images import (
    ImageBlobReference, ImageData, ImageInputPolicy, ImageReference, ImageRequestPolicy, ImageVariant,
)


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class _Transform(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    key: str
    image: ImageBlobReference


_ENCODER = {"pillow": pillow_version, "jpeg": features.version("jpg"),
            "webp": features.version("webp"), "zlib": features.version("zlib")}


class ImageStore:
    def __init__(self, policy: ImageInputPolicy):
        self.policy = policy
        self._semaphore = BoundedSemaphore(policy.max_transform_concurrency)
        self._guard = Lock()
        self._locks: WeakValueDictionary = WeakValueDictionary()

    def _lock(self, key: str):
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = Lock()
                self._locks[key] = lock
            return lock

    def write(self, data: bytes, workspace: str | Path, *, media_type: str,
              directory: str = "objects") -> ContentReference:
        paths = RuntimePaths.current(workspace)
        root = (paths.root / "images" / directory).resolve()
        root.relative_to(paths.boundary)
        root.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(data).hexdigest()
        destination = root / digest
        self._publish(destination, data)
        return ContentReference(path=paths.relative(destination), media_type=media_type,
                                byte_length=len(data), sha256=digest)

    @staticmethod
    def _publish(destination: Path, data: bytes) -> None:
        if destination.is_symlink():
            raise ImageSnapshotError("Image objects may not be symbolic links.")
        if destination.exists():
            if destination.read_bytes() != data:
                raise ImageSnapshotError("Existing immutable image object has changed.")
            return
        descriptor, temporary = tempfile.mkstemp(dir=destination.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, destination)
            except FileExistsError:
                if destination.is_symlink() or destination.read_bytes() != data:
                    raise ImageSnapshotError("Existing immutable image object has changed.")
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def read(self, image: ImageBlobReference, workspace: str | Path) -> bytes:
        ref = image.reference
        limit = max(self.policy.max_image_bytes, self.policy.normalization.max_bytes)
        if ref.byte_length > limit:
            raise ImageSnapshotError("Image snapshot exceeds the configured storage limit.")
        try:
            path = RuntimePaths.current(workspace).resolve(ref.path)
            if path.is_symlink():
                raise ImageSnapshotError("Image snapshots may not be symbolic links.")
            with path.open("rb") as stream:
                data = stream.read(ref.byte_length + 1)
        except (OSError, ValueError) as exc:
            raise ImageSnapshotError(f"Cannot read image snapshot {ref.path}: {exc}") from exc
        if len(data) != ref.byte_length or hashlib.sha256(data).hexdigest() != ref.sha256:
            raise ImageSnapshotError(f"Image snapshot identity mismatch: {ref.path}.")
        read_policy = self.policy.model_copy(update={"max_image_bytes": limit})
        with self._semaphore:
            actual, width, height = inspect_image(data, read_policy, ref.media_type)
        if (width, height) != (image.width, image.height):
            raise ImageSnapshotError("Image snapshot dimensions do not match its reference.")
        return data

    def _blob(self, data, workspace, media_type, width, height):
        return ImageBlobReference(reference=self.write(data, workspace, media_type=media_type),
                                  width=width, height=height)

    def admit(self, image: ImageData | ImageReference, workspace: str | Path) -> ImageReference:
        if isinstance(image, ImageReference):
            data = self.read(image, workspace)
            if image.source is not None:
                self.read(image.source, workspace)
                return image
            source = ImageBlobReference(reference=image.reference, width=image.width, height=image.height)
        else:
            if len(image.data) > 4 * ((self.policy.max_image_bytes + 2) // 3):
                raise ImageRequestLimitExceeded("Image exceeds max_image_bytes.")
            try:
                data = base64.b64decode(image.data, validate=True)
            except ValueError as exc:
                raise ImageDecodeError("Image contains invalid Base64.") from exc
            with self._semaphore:
                media_type, width, height = inspect_image(data, self.policy, image.media_type)
            source = self._blob(data, workspace, media_type, width, height)
        descriptor = {"transform": "normalization-v2", "source": source.reference.sha256,
            "policy": self.policy.normalization.model_dump(mode="json"), "encoder": _ENCODER,
            "color": "srgb-8bit", "orientation": "exif", "resample": "lanczos",
            "png_compress_level": 6, "shrink": [0.85, 0.95]}
        key = fingerprint(descriptor)
        normalized = self._cached_transform(key, workspace, lambda: self._normalize(data, source, workspace))
        return ImageReference(reference=normalized.reference, width=normalized.width, height=normalized.height,
                              source=source, normalization_fingerprint=key)

    def derive(self, image: ImageReference, workspace: str | Path, policy: ImageRequestPolicy) -> ImageVariant:
        if image.source is None:
            image = self.admit(image, workspace)
        data = self.read(image, workspace)
        policy_hash = fingerprint(policy.model_dump(mode="json"))
        descriptor = {"transform": "request-image-v2", "source": image.source.reference.sha256,
            "normalized": image.reference.sha256, "normalization": image.normalization_fingerprint,
            "policy": policy.model_dump(mode="json"), "encoder": _ENCODER,
            "resample": "lanczos", "png_compress_level": 6, "jpeg_subsampling": 0,
            "jpeg_optimize": False, "jpeg_progressive": False, "webp_lossless": True,
            "shrink": [0.85, 0.95]}
        key = fingerprint(descriptor)
        blob = self._cached_transform(key, workspace, lambda: self._derive(data, image, workspace, policy))
        return ImageVariant(source=image, image=blob, key=key, policy_fingerprint=policy_hash, detail=policy.detail)

    def _cached_transform(self, key, workspace, create):
        paths = RuntimePaths.current(workspace)
        root = (paths.root / "images" / "transforms").resolve()
        root.relative_to(paths.boundary)
        root.mkdir(parents=True, exist_ok=True)
        path = root / (key + ".json")
        with self._lock(str(path)):
            if path.is_symlink():
                raise ImageSnapshotError("Image cache records may not be symbolic links.")
            if path.exists():
                try:
                    with path.open("rb") as stream:
                        data = stream.read(64 * 1024)
                    record = _Transform.model_validate_json(data)
                except (OSError, ValueError, ValidationError) as exc:
                    raise ImageSnapshotError("Corrupt image transform record.") from exc
                if record.key != key:
                    raise ImageSnapshotError("Image transform identity mismatch.")
                self.read(record.image, workspace)
            else:
                with self._semaphore:
                    result = create()
                self.read(result, workspace)
                record = _Transform(key=key, image=result)
                data = record.model_dump_json().encode()
                self._publish(path, data)
            note_image_resource(ContentReference(path=paths.relative(path), media_type="application/json",
                byte_length=len(data), sha256=hashlib.sha256(data).hexdigest()), workspace, paths.directory)
            return record.image

    @staticmethod
    def _canonical(data):
        try:
            with Image.open(BytesIO(data)) as opened:
                opened.load()
                profile = opened.info.get("icc_profile")
                orientation = opened.getexif().get(274, 1)
                clean = (opened.mode in ("RGB", "RGBA") and not profile and orientation == 1
                         and not (opened.info.keys() - {"jfif", "jfif_version", "jfif_unit", "jfif_density"})
                         and opened.format != "GIF")
                image = ImageOps.exif_transpose(opened).copy()
                if image.mode.startswith("I;16") or image.mode == "I":
                    image = image.point(lambda value: value * (255 / 65535)).convert("L")
                alpha = image.convert("RGBA").getchannel("A") if (
                    image.mode in ("RGBA", "LA") or "transparency" in image.info) else None
                if profile:
                    color = image if image.mode in ("RGB", "CMYK", "LAB", "L") else image.convert("RGB")
                    image = ImageCms.profileToProfile(color,
                        ImageCms.ImageCmsProfile(BytesIO(profile)), ImageCms.createProfile("sRGB"), outputMode="RGB")
                else:
                    image = image.convert("RGB")
                if alpha is not None and alpha.getextrema()[0] < 255:
                    image.putalpha(alpha)
                image.info.clear()
                return image, clean
        except (OSError, ValueError, ImageCms.PyCMSError) as exc:
            raise ImageDecodeError(f"Cannot normalize image: {exc}") from exc

    @staticmethod
    def _dimensions(width, height, policy):
        scale = min(1, policy.max_dimension / max(width, height),
                    math.sqrt(policy.max_pixels / (width * height)))
        if isinstance(policy, ImageRequestPolicy):
            scale = min(scale, (policy.max_width or width) / width, (policy.max_height or height) / height)
        width, height = max(1, math.floor(width * scale)), max(1, math.floor(height * scale))
        # Clamping the short side to one can exceed the scaled pixel budget.
        if width * height > policy.max_pixels:
            if width >= height:
                width = policy.max_pixels // height
            else:
                height = policy.max_pixels // width
        return width, height

    @staticmethod
    def _encode(image, codec, quality=None):
        output = BytesIO()
        kwargs = {"compress_level": 6} if codec == "PNG" else (
            {"quality": quality, "subsampling": 0, "optimize": False, "progressive": False}
            if codec == "JPEG" else {"lossless": True, "method": 0})
        image.save(output, format=codec, **kwargs)
        return output.getvalue()

    def _normalize(self, data, source, workspace):
        image, clean = self._canonical(data)
        policy = self.policy.normalization
        dimensions = self._dimensions(*image.size, policy)
        if clean and dimensions == image.size and len(data) <= policy.max_bytes:
            return source
        data, media_type, dimensions = self._bounded_encode(image, dimensions, policy.max_bytes,
                                                           ("image/png",), ())
        return self._blob(data, workspace, media_type, *dimensions)

    def _derive(self, data, source, workspace, policy):
        image, clean = self._canonical(data)
        flattened = image.mode == "RGBA" and policy.alpha_background is not None
        if flattened:
            background = Image.new("RGBA", image.size, (*policy.alpha_background, 255))
            image = Image.alpha_composite(background, image).convert("RGB")
        dimensions = self._dimensions(*image.size, policy)
        if (clean and not flattened and dimensions == image.size and len(data) <= policy.max_bytes
                and source.reference.media_type in policy.media_types):
            return ImageBlobReference(reference=source.reference, width=source.width, height=source.height)
        data, media_type, dimensions = self._bounded_encode(image, dimensions, policy.max_bytes,
                                                           policy.media_types, policy.jpeg_qualities)
        return self._blob(data, workspace, media_type, *dimensions)

    def _bounded_encode(self, image, dimensions, limit, media_types, qualities):
        if image.mode == "RGBA" and not ({"image/png", "image/webp"} & set(media_types)):
            raise ImageRequestLimitExceeded("Transparent images require PNG/WebP or an explicit alpha_background.")
        width, height = dimensions
        while True:
            raster = image if (width, height) == image.size else image.resize((width, height), Image.Resampling.LANCZOS)
            smallest = None
            attempts = []
            if "image/png" in media_types:
                attempts.append(("PNG", "image/png", None))
            if image.mode != "RGBA" and "image/jpeg" in media_types:
                attempts.extend(("JPEG", "image/jpeg", quality) for quality in qualities)
            if "image/webp" in media_types:
                attempts.append(("WEBP", "image/webp", None))
            for codec, media_type, quality in attempts:
                data = self._encode(raster, codec, quality)
                smallest = min(smallest, len(data)) if smallest is not None else len(data)
                if len(data) <= limit:
                    return data, media_type, (width, height)
            if max(width, height) == 1:
                raise ImageRequestLimitExceeded("Image cannot fit the encoded-byte limit, even at 1x1.")
            scale = min(0.85, math.sqrt(0.95 * limit / smallest))
            edge = max(1, min(max(width, height) - 1, math.floor(max(width, height) * scale)))
            factor = edge / max(image.size)
            width, height = max(1, math.floor(image.width * factor)), max(1, math.floor(image.height * factor))


_CURRENT: ContextVar[ImageStore | None] = ContextVar("dagent_image_store", default=None)
_UPGRADED: ContextVar[set[str] | None] = ContextVar("dagent_upgraded_image_conversations", default=None)


def note_image_upgrade(conversation_id: str) -> None:
    upgraded = _UPGRADED.get()
    if upgraded is not None:
        upgraded.add(conversation_id)


def was_image_upgraded(conversation_id: str) -> bool:
    return conversation_id in (_UPGRADED.get() or ())


def current_image_store() -> ImageStore:
    return _CURRENT.get() or ImageStore(current_image_policy())


@contextmanager
def image_store_context(store: ImageStore):
    token = _CURRENT.set(store)
    upgrade_token = _UPGRADED.set(set())
    try:
        yield
    finally:
        _UPGRADED.reset(upgrade_token)
        _CURRENT.reset(token)


_RESOURCE_SINK: ContextVar[Callable | None] = ContextVar("dagent_image_resources", default=None)


def note_image_resource(reference, workspace, directory):
    sink = _RESOURCE_SINK.get()
    if sink is not None:
        sink(reference, workspace, directory)


@contextmanager
def image_resource_context(sink):
    token = _RESOURCE_SINK.set(sink)
    try:
        yield
    finally:
        _RESOURCE_SINK.reset(token)

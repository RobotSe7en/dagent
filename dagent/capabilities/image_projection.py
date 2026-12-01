"""Run-scoped image storage, effective model projection, and request evidence."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Sequence
from pathlib import Path

from dagent.capabilities.image_store import current_image_store, note_image_resource
from dagent.capabilities.image_tokens import estimate_image_tokens
from dagent.capabilities.images import current_image_model_policy, current_image_token_estimator
from dagent.capabilities.tools.runtime_paths import RuntimePaths
from dagent.capabilities.workspace import current_workspace_root
from dagent.schemas.images import ImageData, ImageReference, ModelImageManifest, ModelImageOccurrence


def _note(image, workspace):
    directory = RuntimePaths.current(workspace).directory
    note_image_resource(image.reference, workspace, directory)
    if isinstance(image, ImageReference) and image.source is not None:
        note_image_resource(image.source.reference, workspace, directory)


def save_image(image: ImageData | ImageReference, workspace: str | Path) -> ImageReference:
    reference = current_image_store().admit(image, workspace)
    _note(reference, workspace)
    return reference


def project_images(images: Sequence[ImageReference], workspace: str | Path | None = None):
    from dagent.providers.model_io import ModelImage
    workspace = workspace or current_workspace_root(".")
    store, model = current_image_store(), current_image_model_policy()
    projected = []
    for image in images:
        variant = store.derive(image, workspace, model.request)
        data = store.read(variant.image, workspace)
        _note(variant.source, workspace)
        _note(variant.image, workspace)
        estimator = current_image_token_estimator()
        estimate = estimator(variant.image.width, variant.image.height, model) if estimator is not None else None
        if estimate is None:
            estimate = estimate_image_tokens(variant.image.width, variant.image.height, model.token_rule)
        from dagent.schemas.images import ImageTokenEstimate
        if not isinstance(estimate, ImageTokenEstimate):
            raise TypeError("Image estimators must return ImageTokenEstimate or None.")
        projected.append(ModelImage(
            data_url=f"data:{variant.image.reference.media_type};base64,{base64.b64encode(data).decode('ascii')}",
            width=variant.image.width, height=variant.image.height, variant=variant, workspace=str(workspace),
            token_estimate=estimate,
        ))
    return tuple(projected)


def record_image_manifest(call):
    from dataclasses import replace
    from dagent.providers.model_io import request_image_count
    if not request_image_count(call.request):
        return call
    occurrences = []
    for item in call.request.items:
        for index, image in enumerate(getattr(item, "images", ())):
            if image.variant is None:
                from dagent.capabilities.images import ImageInputError
                raise ImageInputError("Visual requests require runtime-prepared image references.")
            occurrences.append(ModelImageOccurrence(source_id=item.source_id, index=index,
                call_id=getattr(item, "call_id", None), variant=image.variant, estimate=image.estimate))
    manifest = ModelImageManifest(model=str(call.payload.get("model", "")), protocol=call.protocol,
        purpose=call.request.purpose, request_fingerprint=call.fingerprint, images=tuple(occurrences))
    workspaces = {image.workspace for item in call.request.items for image in getattr(item, "images", ())}
    if len(workspaces) != 1:
        from dagent.capabilities.images import ImageInputError
        raise ImageInputError("Request images must share a runtime storage boundary.")
    workspace = next(iter(workspaces)) or current_workspace_root(".")
    ref = current_image_store().write(manifest.model_dump_json().encode(), workspace,
        media_type="application/json", directory="requests")
    note_image_resource(ref, workspace, RuntimePaths.current(workspace).directory)
    return replace(call, metadata=call.metadata.model_copy(update={"request_images": ref}))



def validate_prepared_image_resources(call):
    from dagent.capabilities.images import ImageSnapshotError
    store = current_image_store()
    workspaces = set()
    for item in call.request.items:
        for image in getattr(item, "images", ()):
            if image.variant is None or image.workspace is None:
                raise ImageSnapshotError("Missing prepared image storage identity.")
            workspaces.add(image.workspace)
            variant = image.variant
            for blob in (variant.source.source, variant.source, variant.image):
                if blob is not None:
                    store.read(blob, image.workspace)
    reference = call.metadata.request_images
    if reference is None or len(workspaces) != 1:
        raise ImageSnapshotError("Missing request image evidence.")
    workspace = next(iter(workspaces))
    try:
        with RuntimePaths.current(workspace).resolve(reference.path).open("rb") as stream:
            data = stream.read(min(reference.byte_length + 1, 1024 * 1024))
        if len(data) != reference.byte_length or hashlib.sha256(data).hexdigest() != reference.sha256:
            raise ImageSnapshotError("Request image manifest identity mismatch.")
        manifest = ModelImageManifest.model_validate_json(data)
    except (OSError, ValueError) as exc:
        raise ImageSnapshotError(f"Cannot verify request image manifest: {exc}") from exc
    expected = tuple(ModelImageOccurrence(source_id=item.source_id, index=index,
        call_id=getattr(item, "call_id", None), variant=image.variant, estimate=image.estimate)
        for item in call.request.items for index, image in enumerate(getattr(item, "images", ())))
    if manifest.request_fingerprint != call.fingerprint or manifest.images != expected:
        raise ImageSnapshotError("Request image manifest does not describe the frozen request.")

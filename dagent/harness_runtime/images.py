"""Runtime image resource delivery and one-time visual-history import."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from dagent.schemas.images import ImageData, ImageReference
from dagent.schemas.conversation import ConversationItem, item_images
from dagent.capabilities import image_projection
from dagent.capabilities.image_store import image_resource_context, note_image_upgrade


def save_image(image: ImageData | ImageReference, workspace: str | Path) -> ImageReference:
    from dagent.harness_runtime.conversation_changes import note_resource
    with image_resource_context(note_resource):
        return image_projection.save_image(image, workspace)


def project_images(images, workspace=None):
    from dagent.harness_runtime.conversation_changes import note_resource
    with image_resource_context(note_resource):
        return image_projection.project_images(images, workspace)


def source_images(items: Sequence[ConversationItem]) -> tuple[ImageReference, ...]:
    return tuple(image for item in items for image in item_images(item))


def merge_image_references(*groups: Sequence[ImageReference]) -> tuple[ImageReference, ...]:
    return tuple({(image.reference.path, image.reference.sha256): image
                  for group in groups for image in group}.values())


def upgrade_image_conversation(conversation, workspace):
    """Import v5 sources once, preserving original objects and message identity."""
    from dagent.schemas.conversation import UserMessage, conversation_with_images
    if conversation.schema_version != 5:
        return conversation
    def upgrade_item(item):
        changes = {}
        if hasattr(item, "images") and item.images:
            changes["images"] = tuple(save_image(image, workspace) for image in item.images)
        if getattr(item, "model_display", None) is not None and item.model_display.images:
            changes["model_display"] = item.model_display.model_copy(update={
                "images": tuple(save_image(image, workspace) for image in item.model_display.images)})
        if isinstance(item, UserMessage) and item.result_observations:
            changes["result_observations"] = tuple(upgrade_item(result) for result in item.result_observations)
        return item.model_copy(update=changes) if changes else item
    summary = conversation.summary
    if summary is not None and summary.images:
        summary = summary.model_copy(update={"images": tuple(save_image(image, workspace) for image in summary.images),
                                             "image_manifest": None})
    note_image_upgrade(conversation.id)
    return conversation_with_images(conversation.model_copy(update={
        "items": tuple(upgrade_item(item) for item in conversation.items), "summary": summary,
        "revision": conversation.revision + 1, "schema_version": 6}))

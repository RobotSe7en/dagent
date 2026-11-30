"""Normalize large capability outputs into bounded workspace references."""

from __future__ import annotations

from dagent.harness_runtime.conversation_changes import note_resource

import base64
import asyncio
import hashlib
import json
import mimetypes
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from collections.abc import Callable, Iterable
import warnings
from uuid import uuid4

from dagent.schemas.images import ImageData
from dagent.schemas.conversation import ImageReference
from dagent.harness_runtime.images import save_image

from dagent.schemas import CapabilityResult
from dagent.schemas.common import validate_runtime_directory
from dagent.schemas.context import ResultStoragePolicy
from dagent.schemas.conversation import (
    ContentReference,
    InlineContent,
    StoredContent,
    ConversationItem,
    ContextSummary,
    ResultObservation,
    ToolResultMessage,
    UserMessage,
    AssistantMessage,
)
from dagent.schemas.retention import ResultRetention, ResultStorageWarning
from dagent.schemas.common import Boundary
from dagent.capabilities.tools.boundary import enforce_path_allowed
from dagent.capabilities.tools.runtime_paths import RuntimePaths
from dagent.harness_runtime.capability_executor import detach_containers
from dagent.harness_runtime.result_projection import file_readable_text, result_references


class ResultStorageError(RuntimeError):
    """Required result data could not be persisted; execution already occurred."""

    def __init__(self, result: CapabilityResult, field: str, cause: OSError) -> None:
        self.result = result
        self.field = field
        retention = result.retention or ResultRetention()
        warning = ResultStorageWarning(
            field=field, error_type=type(cause).__name__, message=str(cause)
        )
        updates: dict[str, Any] = {}
        unavailable = retention.unavailable_fields
        if isinstance(result.value, (bytes, bytearray, memoryview)):
            updates["value"] = None
            unavailable = (*unavailable, "value")
        if any(isinstance(image, ImageData) for image in result.images):
            updates["images"] = tuple(image for image in result.images if isinstance(image, ImageReference))
            unavailable = (*unavailable, "images")
        updates["retention"] = retention.model_copy(
            update={
                "storage_warnings": (*retention.storage_warnings, warning),
                "unavailable_fields": unavailable,
            }
        )
        self.audit_result = result.model_copy(update=updates)
        super().__init__(f"Cannot save required result {field}: {cause}")


class ResultStore:
    """Run-scoped filesystem owner used before, never during, projection."""

    def __init__(
        self,
        workspace_path: str | Path,
        runtime_directory: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        read_boundary: Boundary | None = None,
    ) -> None:
        self.workspace = Path(workspace_path).expanduser().resolve()
        self.paths = RuntimePaths.current(self.workspace, validate_runtime_directory(runtime_directory))
        self.snapshot_root = (self.paths.root / "history").resolve()
        self.snapshot_root.relative_to(self.paths.boundary)
        self.root = (self.paths.root / "results").resolve()
        self.root.relative_to(self.paths.boundary)
        self.on_event = on_event
        self.read_boundary = read_boundary

    def files_readable(self) -> bool:
        """Whether the read boundary lets the model open overflow and archive files.

        Only the folder paths are checked; no file is opened.
        """

        if self.read_boundary is None:
            return True
        try:
            for root in (self.root, self.snapshot_root):
                enforce_path_allowed(self.paths.relative(root), self.read_boundary, self.workspace)
        except (PermissionError, ValueError):
            return False
        return True

    def read_reference(self, reference: ContentReference) -> bytes:
        """Read a saved file as it is now; its contents are not checked."""

        return self.paths.resolve(reference.path).read_bytes()

    def snapshot_text(self, text: str) -> ContentReference:
        """Save a compaction archive under a stable, content-addressed path."""

        data = text.encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        root = self.snapshot_root.resolve()
        root.relative_to(self.paths.boundary)
        target = (root / f"{digest}.txt").resolve()
        target.relative_to(root)
        if target.exists():
            reference = ContentReference(
                path=self.paths.relative(target),
                media_type="text/plain; charset=utf-8", byte_length=len(data),
                sha256=digest, preview=_head_tail_preview(text),
            )
            note_resource(reference, self.workspace, self.paths.directory)
            return reference
        return _write_reference(
            self.workspace, root, target.name, data,
            media_type="text/plain; charset=utf-8", preview=_head_tail_preview(text),
            paths=self.paths, sha256=digest,
        )

    def index_summary_images(self, summary: ContextSummary) -> ContextSummary:
        """Keep visual recovery paths in a JSONL index, outside model context."""

        if not summary.images:
            return summary
        manifest = self.snapshot_text(
            "".join(image.model_dump_json() + "\n" for image in summary.images)
        )
        return summary.model_copy(update={"image_manifest": manifest})

    def text_reference(
        self, identity: str, text: str, *, field: str = "content"
    ) -> ContentReference:
        """Name the overflow file for ``text`` without writing it."""

        target = (self.root / _result_filename(identity, field, ".txt")).resolve()
        target.relative_to(self.root)
        return ContentReference(
            path=self.paths.relative(target),
            media_type="text/plain; charset=utf-8",
            byte_length=len(text.encode("utf-8")),
            preview=_head_tail_preview(text),
        )

    def write_text(self, reference: ContentReference, text: str) -> ContentReference:
        """Write ``text`` to the overflow file that ``text_reference`` named."""

        return _write_reference(
            self.workspace,
            self.root,
            PurePosixPath(reference.path).name,
            text.encode("utf-8"),
            media_type=reference.media_type,
            preview=reference.preview,
            paths=self.paths,
        )

    def save_text(
        self, identity: str, text: str, *, field: str = "content"
    ) -> ContentReference:
        return self.write_text(self.text_reference(identity, text, field=field), text)

    def warning(self, identity: str, field: str, exc: OSError) -> ResultStorageWarning:
        warning = ResultStorageWarning(
            field=field, error_type=type(exc).__name__, message=str(exc)
        )
        warnings.warn(
            f"Result storage warning ({identity}, {field}): {exc}",
            RuntimeWarning,
            stacklevel=2,
        )
        if self.on_event:
            self.on_event(
                {
                    "type": "tool_result_storage_warning",
                    "invocation_id": identity,
                    "warning": warning.model_dump(mode="json"),
                }
            )
        return warning

    def ensure(
        self, item: ToolResultMessage | ResultObservation, *, identity: str | None = None,
    ) -> ToolResultMessage | ResultObservation:
        """Write a shortened inline result to an overflow file.

        ``identity`` names the file; it defaults to the item id and must be
        unique in the workspace (observation ids are unique only per message).
        """

        identity = identity or item.id
        refs = result_references(item)
        reference_storage_failed = item.retention and any(
            warning.field == "references" for warning in item.retention.storage_warnings
        )
        if len(refs) > 4 and not reference_storage_failed:
            try:
                manifest = self.save_text(
                    identity,
                    "\n".join(ref.model_dump_json() for ref in refs),
                    field="references",
                )
                field = (
                    "artifacts" if isinstance(item, ToolResultMessage) else "references"
                )
                item = item.model_copy(update={field: (manifest,)})
            except OSError as exc:
                warning = self.warning(item.id, "references", exc)
                retention = item.retention or ResultRetention()
                item = item.model_copy(
                    update={
                        "retention": retention.model_copy(
                            update={
                                "storage_warnings": (
                                    *retention.storage_warnings,
                                    warning,
                                )
                            }
                        )
                    }
                )
        if isinstance(item.content, ContentReference):
            return item
        retention = item.retention or ResultRetention()
        if retention.storage_warnings or retention.window_start is not None:
            return item
        try:
            reference = self.save_text(identity, item.content.text)
        except OSError as exc:
            warning = self.warning(item.id, "content", exc)
            return item.model_copy(
                update={
                    "retention": retention.model_copy(
                        update={
                            "storage_warnings": (*retention.storage_warnings, warning)
                        }
                    )
                }
            )
        return item.model_copy(update={"content": reference})

    def archive(
        self, previous: ContextSummary | None, items: Iterable[ConversationItem]
    ) -> tuple[ContentReference | None, bool]:
        """Append archived results to the legacy result manifest.

        Returns the manifest and whether the earlier manifest could not be
        opened; its entries are then left out instead of failing compaction.
        The earlier manifest is copied as it is, without checking it.
        """

        previous_ref = previous.result_manifest if previous else None
        archived_items = tuple(items)
        has_results = any(
            isinstance(item, ToolResultMessage)
            or (isinstance(item, UserMessage) and item.result_observations)
            for item in archived_items
        )
        if not has_results:
            return previous_ref, False
        earlier = None
        if previous_ref:
            try:
                earlier = self.paths.resolve(previous_ref.path).open("rb")
            except (OSError, ValueError):
                earlier = None

        def chunks() -> Iterable[bytes]:
            if earlier is not None:
                yield from iter(lambda: earlier.read(65536), b"")
            for item in archived_items:
                if isinstance(item, AssistantMessage) and item.tool_calls:
                    yield (
                        json.dumps(
                            {
                                "type": "tool_calls",
                                "calls": [
                                    call.model_dump(mode="json")
                                    for call in item.tool_calls
                                ],
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    ).encode("utf-8")
                results = (
                    (item,)
                    if isinstance(item, ToolResultMessage)
                    else (
                        item.result_observations
                        if isinstance(item, UserMessage)
                        else ()
                    )
                )
                for result in results:
                    # Results are archived as they are; compaction writes no
                    # tool-output files and never opens existing ones.
                    yield (result.model_dump_json() + "\n").encode("utf-8")

        try:
            manifest = _write_chunks(
                self.workspace,
                self.root,
                None,
                chunks(),
                media_type="application/x-ndjson",
                preview="Earlier tool results and calls (JSONL)",
                paths=self.paths,
                hashed=True,
            )
        except OSError as exc:
            self.warning("compaction", "manifest", exc)
            raise
        finally:
            if earlier is not None:
                earlier.close()
        return manifest, previous_ref is not None and earlier is None


@dataclass(frozen=True)
class NormalizedCapabilityResult:
    """Bounded capability result plus typed externalization provenance."""

    result: CapabilityResult
    content: StoredContent
    references: tuple[ContentReference, ...]
    value_reference: ContentReference | None = None


def normalize_capability_result(
    result: CapabilityResult,
    *,
    workspace_path: str | Path,
    runtime_directory: str,
    policy: ResultStoragePolicy,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    result_files: bool = True,
    detach_value: bool = True,
    _image_snapshots: tuple[ImageReference, ...] | None = None,
) -> NormalizedCapabilityResult:
    """Return a checkpoint-safe result plus model/audit content references.

    ``result_files`` is false when the model that reads this result cannot
    open saved files: display text is then kept inline instead of overflowing
    to a file, and its display is bounded later. Text containing NUL is also
    kept inline, since read_file cannot open it. Values and artifacts are data and are stored by size either way.
    """

    workspace = Path(workspace_path).expanduser().resolve()
    paths = RuntimePaths.current(workspace, validate_runtime_directory(runtime_directory))
    try:
        result_root = (paths.root / "results").resolve()
        result_root.relative_to(paths.boundary)
    except ValueError as exc:
        raise ValueError("runtime_directory escapes the run workspace.") from exc
    references: list[ContentReference] = []
    content_reference: ContentReference | None = result.content_reference
    store = ResultStore(workspace, runtime_directory, on_event)
    # Names this execution's files. Invocation ids can repeat (a ToolAgent
    # uses the provider's call id, often "call_0"), so a fresh suffix keeps
    # one execution from overwriting another's files. A result is normalized
    # once, so the files are not duplicated.
    file_identity = f"{result.invocation_id}/{uuid4().hex}"
    retention = result.retention or ResultRetention()
    if on_event:
        for warning in retention.storage_warnings:
            on_event(
                {
                    "type": "tool_result_storage_warning",
                    "invocation_id": result.invocation_id,
                    "warning": warning.model_dump(mode="json"),
                }
            )

    display_content = _display_content(result)
    content_bytes = display_content.encode("utf-8")
    if (
        result_files
        and content_reference is None
        and len(content_bytes) > policy.max_inline_bytes
        and retention.window_start is None
        and file_readable_text(display_content)
    ):
        try:
            content_reference = store.save_text(file_identity, display_content)
        except OSError as exc:
            warning = store.warning(result.invocation_id, "content", exc)
            retention = retention.model_copy(
                update={
                    "storage_warnings": (*retention.storage_warnings, warning),
                }
            )
    if content_reference is not None:
        references.append(content_reference)
        stored_content: StoredContent = content_reference
        normalized_content = content_reference.preview
    else:
        stored_content = InlineContent(text=display_content)
        normalized_content = display_content

    normalized_images = []
    image_artifacts = {}
    for image_index, image in enumerate(result.images):
        try:
            snapshot = (_image_snapshots[image_index] if _image_snapshots is not None
                        else save_image(image, workspace))
        except OSError as exc:
            raise ResultStorageError(result, f"images[{image_index}]", exc) from exc
        normalized_images.append(snapshot)
        references.append(snapshot.reference)
        if snapshot.source is not None and snapshot.source.reference != snapshot.reference:
            references.append(snapshot.source.reference)
        if isinstance(image, ImageData):
            image_artifacts[image.data] = snapshot.reference
    normalized_artifacts: list[dict[str, Any]] = []
    for index, artifact in enumerate(result.artifacts):
        if artifact.get("type") == "image" and artifact.get("data") in image_artifacts:
            normalized_artifacts.append(image_artifacts[artifact["data"]].model_dump(mode="json"))
            continue
        try:
            normalized, reference = _normalize_artifact(
                workspace,
                result_root,
                file_identity,
                index,
                artifact,
                paths=paths,
            )
        except OSError as exc:
            raise ResultStorageError(result, f"artifacts[{index}]", exc) from exc
        normalized_artifacts.append(normalized)
        if reference is not None:
            references.append(reference)

    normalized_value = result.value
    value_reference: ContentReference | None = None
    if result.value is None and content_reference is not None:
        normalized_value = content_reference.model_dump(mode="json")
        value_reference = content_reference
    value_media_type = "application/json"
    value_extension = ".json"
    if result.value is None:
        encoded_value = b""
    elif isinstance(result.value, (bytes, bytearray, memoryview)):
        encoded_value = bytes(result.value)
        value_media_type = "application/octet-stream"
        value_extension = ".bin"
    else:
        try:
            encoded_value = json.dumps(
                result.value,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise TypeError(
                "Capability result value must be JSON-serializable or bytes."
            ) from exc
    if result.value is not None and (
        isinstance(result.value, (bytes, bytearray, memoryview))
        or len(encoded_value) > policy.max_inline_bytes
    ):
        value_reference = _write_required_reference(
            result,
            "value",
            workspace,
            result_root,
            _result_filename(file_identity, "value", value_extension),
            encoded_value,
            media_type=value_media_type,
            preview=(
                ""
                if value_media_type == "application/octet-stream"
                else _head_tail_preview(
                    encoded_value.decode("utf-8"),
                    limit=min(8192, max(256, policy.max_inline_bytes // 2)),
                )
            ),
            paths=paths,
        )
        references.append(value_reference)
        normalized_value = value_reference.model_dump(mode="json")
        normalized_artifacts.append(value_reference.model_dump(mode="json"))

    normalized_text_fields: dict[str, Any] = {}
    for field_name in ("stdout", "stderr", "error"):
        field_value = getattr(result, field_name)
        if not field_value:
            continue
        encoded = field_value.encode("utf-8")
        if (not result_files or len(encoded) <= policy.max_inline_bytes
                or not file_readable_text(field_value)):
            continue
        try:
            reference = store.save_text(
                file_identity, field_value, field=field_name
            )
        except OSError as exc:
            warning = store.warning(result.invocation_id, field_name, exc)
            retention = retention.model_copy(
                update={
                    "storage_warnings": (*retention.storage_warnings, warning),
                }
            )
            continue
        references.append(reference)
        normalized_text_fields[field_name] = reference.preview

    normalized_result = result.model_copy(
        update={
            "content": normalized_content,
            "content_reference": content_reference,
            "retention": retention,
            # Recorded as returned: a tool that keeps and later changes the
            # object does not change a conversation's result.
            "value": detach_containers(normalized_value) if detach_value else normalized_value,
            "artifacts": normalized_artifacts,
            "images": tuple(normalized_images),
            **normalized_text_fields,
        }
    )
    if result.content_reference is not None:
        # Files written here are announced by the writer; a tool-written file
        # is announced as reported, without opening it.
        note_resource(result.content_reference, workspace, store.paths.directory)
    return NormalizedCapabilityResult(
        result=normalized_result,
        content=stored_content,
        references=tuple(references),
        value_reference=value_reference,
    )


def _display_content(result: CapabilityResult) -> str:
    if result.status == "completed":
        return result.content
    prefix = (
        "[BOUNDARY_VIOLATION]"
        if result.stop_reason == "BoundaryViolation"
        else "[TOOL_ERROR]"
    )
    return f"{prefix} {result.error or result.content}".rstrip()


def _normalize_artifact(
    workspace: Path,
    root: Path,
    invocation_id: str,
    index: int,
    artifact: dict[str, Any],
    *,
    paths: RuntimePaths,
) -> tuple[dict[str, Any], ContentReference | None]:
    data = artifact.get("data")
    if data is None:
        if artifact.get("type") in {"image", "audio"}:
            raise ValueError("MCP image/audio result is missing base64 data.")
        return dict(artifact), None
    if not isinstance(data, str):
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
    else:
        try:
            encoded = base64.b64decode(data, validate=True)
        except (ValueError, TypeError) as exc:
            if artifact.get("type") in {"image", "audio"}:
                raise ValueError(
                    "MCP image/audio result contains invalid base64 data."
                ) from exc
            encoded = data.encode("utf-8")
    media_type = str(artifact.get("mime_type") or "application/octet-stream")
    extension = mimetypes.guess_extension(media_type.split(";", 1)[0]) or ".bin"
    reference = _write_reference(
        workspace,
        root,
        _result_filename(invocation_id, f"artifact-{index}", extension),
        encoded,
        media_type=media_type,
        preview="",
        paths=paths,
    )
    normalized = {key: value for key, value in artifact.items() if key != "data"}
    normalized.update(reference.model_dump(mode="json"))
    return normalized, reference


def _result_filename(identity: str, field_name: str, extension: str) -> str:
    # The identity is hashed only to make an arbitrary id a safe file name;
    # callers pass an identity that is unique within the run workspace.
    identity_digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return f"{identity_digest}-{field_name}{extension}"


def _write_required_reference(
    result: CapabilityResult, field: str, *args: Any, **kwargs: Any
) -> ContentReference:
    try:
        return _write_reference(*args, **kwargs)
    except OSError as exc:
        raise ResultStorageError(result, field, exc) from exc


def _write_reference(
    workspace: Path,
    root: Path,
    filename: str,
    data: bytes,
    *,
    media_type: str,
    preview: str,
    paths: RuntimePaths | None = None,
    sha256: str | None = None,
) -> ContentReference:
    return _write_chunks(
        workspace, root, filename, (data,), media_type=media_type, preview=preview,
        paths=paths, sha256=sha256,
    )


def _write_chunks(
    workspace: Path,
    root: Path,
    filename: str | None,
    chunks: Iterable[bytes],
    *,
    media_type: str,
    preview: str,
    paths: RuntimePaths | None = None,
    hashed: bool = False,
    sha256: str | None = None,
) -> ContentReference:
    """Write one file atomically.

    Only compaction archives carry a digest; it names and links them. Pass a
    digest the caller already has as ``sha256``, or ``hashed`` to compute it
    while writing. Tool output and data files carry no digest. An unnamed file
    is a hashed result manifest.
    """

    if filename is None and not hashed:
        raise ValueError("An unnamed result file must be hashed.")
    root.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256() if hashed else None
    length = 0
    descriptor, temporary_name = tempfile.mkstemp(prefix=".result-", dir=root)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            for data in chunks:
                handle.write(data)
                if digest is not None:
                    digest.update(data)
                length += len(data)
            handle.flush()
            os.fsync(handle.fileno())
        name = filename or f"manifest-{digest.hexdigest()}.jsonl"
        target = (root / name).resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise ValueError(
                "Capability result filename escapes result storage."
            ) from exc
        os.replace(temporary_name, target)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    relative = (paths or RuntimePaths.current(workspace)).relative(target)
    reference = ContentReference(
        path=relative,
        media_type=media_type,
        byte_length=length,
        sha256=digest.hexdigest() if digest is not None else sha256,
        preview=preview,
    )
    note_resource(reference, workspace, (paths or RuntimePaths.current(workspace)).directory)
    return reference


def _head_tail_preview(text: str, *, limit: int = 8192) -> str:
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    tail = limit - head
    return text[:head] + "\n...[EXTERNALIZED]...\n" + text[-tail:]


__all__ = ["NormalizedCapabilityResult", "normalize_capability_result"]


async def normalize_capability_result_async(result: CapabilityResult, **kwargs) -> NormalizedCapabilityResult:
    snapshots = None
    if result.images:
        workspace = kwargs["workspace_path"]
        def admit():
            try:
                return tuple(save_image(image, workspace) for image in result.images)
            except OSError as exc:
                raise ResultStorageError(result, "images", exc) from exc
        snapshots = await asyncio.to_thread(admit)
    return normalize_capability_result(result, _image_snapshots=snapshots, **kwargs)

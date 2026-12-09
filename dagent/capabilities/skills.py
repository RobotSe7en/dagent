"""Progressive-disclosure skill capabilities and local skill storage."""

from __future__ import annotations

import codecs
import hashlib
import io
import mimetypes
import os
import stat
import threading
import json
import shutil
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable
from zipfile import BadZipFile, ZipFile

import yaml

from dagent.capabilities.catalog import CapabilityCatalog
from dagent.capabilities.decorator import CapabilityBinding
from dagent.capabilities.images import ImageInputError, current_image_policy, inspect_image
from dagent.capabilities.tools.boundary import enforce_path_allowed
from dagent.capabilities.tools.runtime_paths import RuntimePaths
from dagent.capabilities.workspace import _WORKSPACE_ROOT
from dagent.schemas.images import ImageData
from dagent.schemas.common import RiskLevel
from dagent.schemas import CapabilityDefinition, CapabilityInvocation, CapabilityPolicy, CapabilityResult


MAX_SKILL_PACKAGE_BYTES = 10 * 1024 * 1024
MAX_SKILL_PACKAGE_FILES = 256
MAX_SKILL_PACKAGE_FILE_BYTES = 1024 * 1024
MAX_SKILL_PACKAGE_DIRECTORY_DEPTH = 10


class SkillStoreError(ValueError):
    """Raised when local skill storage cannot satisfy a request."""


class SkillNotFoundError(SkillStoreError):
    """Raised when a requested skill cannot be found."""


class SkillAmbiguousError(SkillStoreError):
    """Raised when a skill query matches more than one skill."""

    def __init__(self, name: str, matches: list[SkillEntry]) -> None:
        super().__init__(f"Skill '{name}' is ambiguous.")
        self.matches = matches


class SkillPermissionError(SkillStoreError):
    """Raised when a skill store operation targets a non-managed skill."""


class SkillValidationError(SkillStoreError):
    """A skill failed content validation or a caller's write validator."""


SkillContentKind = Literal["text", "image", "binary"]


@dataclass(frozen=True)
class SkillStorageLimits:
    max_package_bytes: int = MAX_SKILL_PACKAGE_BYTES
    max_package_files: int = MAX_SKILL_PACKAGE_FILES
    max_text_file_bytes: int = MAX_SKILL_PACKAGE_FILE_BYTES
    max_binary_file_bytes: int = 25 * 1024 * 1024
    max_skill_total_bytes: int = 50 * 1024 * 1024
    max_directory_depth: int = MAX_SKILL_PACKAGE_DIRECTORY_DEPTH
    max_nested_archive_entries: int = 4096
    max_nested_archive_uncompressed_bytes: int = 256 * 1024 * 1024

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{field.name} must be a positive integer.")


@dataclass(frozen=True)
class SkillWriteContext:
    operation: Literal["install", "save_directory"]
    qualified_name: str
    file_path: str | None
    metadata: dict[str, Any]
    text_content: str | None = None
    binary_content: bytes | None = None
    media_type: str | None = None


SkillWriteValidator = Callable[[SkillWriteContext], None]


@dataclass(frozen=True)
class SkillEntry:
    name: str
    description: str
    category: str | None
    skill_dir: Path
    skill_file: Path
    metadata: dict[str, Any]
    managed: bool = False

    def as_list_item(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "path": str(self.skill_file),
            "managed": self.managed,
        }

    @property
    def qualified_name(self) -> str:
        return f"{self.category}/{self.name}" if self.category else self.name


@dataclass(frozen=True)
class SkillView:
    skill: SkillEntry
    content: str
    path: Path
    metadata: dict[str, Any]
    linked_files: dict[str, list[str]]
    file_path: str | None = None
    content_kind: SkillContentKind = "text"
    media_type: str | None = None
    byte_length: int | None = None
    sha256: str | None = None
    image_size: tuple[int, int] | None = None

    @property
    def name(self) -> str:
        return self.skill.name

    @property
    def description(self) -> str:
        return self.skill.description

    @property
    def category(self) -> str | None:
        return self.skill.category

    @property
    def skill_dir(self) -> Path:
        return self.skill.skill_dir

    def as_payload(self) -> dict[str, Any]:
        payload = {
            "skill": self.skill.as_list_item(),
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "path": str(self.path),
            "skill_dir": str(self.skill_dir),
            "metadata": self.metadata,
            "content": self.content,
            "linked_files": self.linked_files,
        }
        payload["content_kind"] = self.content_kind
        for key in ("media_type", "byte_length", "sha256"):
            if (value := getattr(self, key)) is not None:
                payload[key] = value
        if self.image_size is not None:
            payload["width"], payload["height"] = self.image_size
        if self.file_path is not None:
            payload["file_path"] = self.file_path
        return payload


@dataclass(frozen=True)
class SkillBinaryAsset:
    skill: SkillEntry
    file_path: str
    media_type: str
    data: bytes
    sha256: str


@runtime_checkable
class SkillStoreProtocol(Protocol):
    def list(self) -> list[SkillEntry]: ...
    def view(self, name: str, file_path: str | None = None) -> SkillView: ...
    def read_bytes(self, name: str, file_path: str, *, max_bytes: int | None = None) -> SkillBinaryAsset: ...
    def exists(self, qualified_name: str) -> bool: ...


@runtime_checkable
class MutableSkillStoreProtocol(SkillStoreProtocol, Protocol):
    def install(self, content: bytes | str, *, filename: str | None = None,
                name: str | None = None, description: str | None = None,
                category: str | None = None) -> SkillView: ...
    def delete(self, name: str) -> None: ...
    def save_directory(self, source_dir: str | Path, *, name: str | None = None,
                       category: str | None = None, overwrite: bool = False) -> SkillView: ...


class SkillStore:
    """Filesystem-backed skill listing, reading, installing, and deletion."""

    def __init__(
        self,
        roots: list[str | Path] | None = None,
        *,
        managed_root: str | Path | None = None,
        limits: SkillStorageLimits | None = None,
        write_validator: SkillWriteValidator | None = None,
        shadow_managed: bool = False,
    ) -> None:
        self.roots = [Path(root) for root in (roots if roots is not None else default_skill_roots())]
        self.managed_root = Path(managed_root) if managed_root is not None else default_managed_skill_root()
        self.limits = limits or SkillStorageLimits()
        self._explicit_limits = limits is not None
        self.write_validator = write_validator
        self.shadow_managed = shadow_managed
        if shadow_managed:
            self._ensure_managed_root()

    def list(self) -> list[SkillEntry]:
        entries = scan_skill_roots(self.roots, managed_root=self.managed_root)
        if self.shadow_managed:
            managed = {entry.qualified_name for entry in entries if entry.managed}
            entries = [entry for entry in entries if entry.managed or entry.qualified_name not in managed]
        return entries

    def view(self, name: str, file_path: str | None = None) -> SkillView:
        """Read a skill. Digests and lengths describe original bytes, including frontmatter."""
        return self._view_entry(self._resolve_skill(name), file_path)

    def _view_entry(self, skill: SkillEntry, file_path: str | None = None) -> SkillView:
        target = _resolve_skill_file(skill, file_path) if file_path else skill.skill_file
        size = target.stat().st_size
        with target.open("rb") as stream:
            head = stream.read(8192)
        kind: SkillContentKind = "text"
        media_type = _media_type(head, target.name)
        image_size = None
        if file_path and media_type.startswith("image/") and _image_media_type(head):
            kind = "image"
            from PIL import Image, UnidentifiedImageError
            try:
                with Image.open(target) as picture:
                    image_size = picture.size
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
                pass
            content = f"Image asset: {file_path}."
        elif file_path and not _text_probe(head, size):
            kind = "binary"
            content = f"Binary asset: {file_path}. Use path or skill_dir with document tools."
        else:
            if self._explicit_limits and size > self.limits.max_text_file_bytes:
                raise SkillStoreError("Skill text file is too large.")
            try:
                content = target.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                if not file_path:
                    raise
                kind = "binary"
                content = f"Binary asset: {file_path}. Use path or skill_dir with document tools."
        metadata, linked = {}, {}
        if not file_path:
            metadata, content = read_skill_markdown_text(content)
            linked = list_linked_files(skill.skill_dir)
        return SkillView(skill, content, target, metadata, linked,
                         file_path=Path(file_path).as_posix() if file_path else None,
                         content_kind=kind, media_type=media_type, byte_length=size,
                         sha256=_file_digest(target), image_size=image_size)

    def read_bytes(self, name: str, file_path: str, *, max_bytes: int | None = None) -> SkillBinaryAsset:
        skill = self._resolve_skill(name)
        target = _resolve_skill_file(skill, file_path)
        limit = self.limits.max_binary_file_bytes if max_bytes is None else max_bytes
        if type(limit) is not int or limit < 1:
            raise SkillStoreError("max_bytes must be a positive integer.")
        data = _read_limited(target, limit)
        return SkillBinaryAsset(skill, Path(file_path).as_posix(), _media_type(data[:8192], target.name),
                                data, hashlib.sha256(data).hexdigest())

    def save_directory(self, source_dir: str | Path, *, name: str | None = None,
                       category: str | None = None, overwrite: bool = False) -> SkillView:
        source = Path(source_dir)
        if source.is_symlink() or not source.is_dir():
            raise SkillValidationError("source_dir must be a real skill directory.")
        source = source.resolve()
        if _is_relative_to(source, self.managed_root) or _is_relative_to(self.managed_root, source):
            raise SkillValidationError("Source and managed skill directories must not overlap.")
        files: dict[str, bytes] = {}
        def walk(directory: Path, depth: int) -> None:
            if depth > self.limits.max_directory_depth:
                raise SkillValidationError("Skill directory is too deep.")
            with os.scandir(directory) as entries:
                for item in sorted(entries, key=lambda item: item.name):
                    if item.is_symlink() or item.name.startswith("."):
                        raise SkillValidationError(f"Hidden paths and symlinks are not allowed: {item.name}")
                    relative = Path(item.path).relative_to(source)
                    if depth == 0 and item.name != "SKILL.md" and item.name not in _LINKED_DIRS:
                        raise SkillValidationError(f"Unsupported top-level skill path: {item.name}")
                    if item.is_dir(follow_symlinks=False):
                        if depth == 0 and item.name == "SKILL.md":
                            raise SkillValidationError("SKILL.md must be a regular file.")
                        walk(Path(item.path), depth + 1)
                    elif item.is_file(follow_symlinks=False):
                        if depth == 0 and item.name != "SKILL.md":
                            raise SkillValidationError("Linked assets must be inside a skill subdirectory.")
                        if len(files) >= self.limits.max_package_files:
                            raise SkillValidationError("Skill contains too many files.")
                        limit = (self.limits.max_text_file_bytes if relative.parts[0] in
                                 {"SKILL.md", "references", "scripts"} else self.limits.max_binary_file_bytes)
                        data = _read_limited(Path(item.path), limit)
                        _validate_asset(relative.as_posix(), data, self.limits)
                        files[relative.as_posix()] = data
                        if sum(map(len, files.values())) > self.limits.max_skill_total_bytes:
                            raise SkillValidationError("Skill exceeds total byte limit.")
                    else:
                        raise SkillValidationError(f"Skill contains a non-regular file: {relative}")
        walk(source, 0)
        if "SKILL.md" not in files:
            raise SkillValidationError("Skill directory must contain SKILL.md.")
        metadata, body = read_skill_markdown_text(_ensure_text(files["SKILL.md"]))
        resolved_name = _clean_name(name or metadata.get("name"), field="Skill name")
        resolved_category = _clean_optional_name(category if category is not None else metadata.get("category"),
                                                 field="Skill category")
        metadata.update(name=resolved_name, description=_skill_description(
            body, description=None, metadata_description=metadata.get("description")))
        if resolved_category:
            metadata["category"] = resolved_category
        else:
            metadata.pop("category", None)
        rendered = _format_skill_markdown(metadata, body)
        parsed, parsed_body = read_skill_markdown_text(rendered)
        if parsed != metadata or parsed_body != body.strip():
            raise SkillValidationError("Skill frontmatter must survive YAML serialization.")
        files["SKILL.md"] = rendered.encode("utf-8")
        if len(files["SKILL.md"]) > self.limits.max_text_file_bytes or sum(map(len, files.values())) > self.limits.max_skill_total_bytes:
            raise SkillValidationError("Normalized skill exceeds storage limits.")
        return self._commit_files(files, resolved_name, resolved_category, metadata,
                                  operation="save_directory", overwrite=overwrite)

    def install(
        self,
        content: bytes | str,
        *,
        filename: str | None = None,
        name: str | None = None,
        description: str | None = None,
        category: str | None = None,
    ) -> SkillView:
        self._ensure_managed_root()
        if _is_zip_install(content, filename):
            if name or description or category:
                raise SkillStoreError("Skill package metadata overrides are only supported for Markdown installs.")
            return self._install_package(_ensure_bytes(content), filename or "skill.zip")
        return self._install_markdown(
            _ensure_text(content),
            filename=filename,
            name=name,
            description=description,
            category=category,
        )

    def delete(self, name: str) -> None:
        self._ensure_managed_root()
        skill = self._resolve_skill(name)
        managed_root = self.managed_root.resolve()
        skill_dir = skill.skill_dir.resolve()
        if not skill.managed or not _is_relative_to(skill_dir, managed_root) or skill_dir == managed_root:
            raise SkillPermissionError("Only skills installed under the managed skill root can be deleted.")
        shutil.rmtree(skill_dir)
        parent = skill_dir.parent
        if parent != managed_root:
            try:
                parent.rmdir()
            except OSError:
                pass

    def exists(self, qualified_name: str) -> bool:
        return any(skill.qualified_name == qualified_name for skill in self.list())

    def _resolve_skill(self, name: str) -> SkillEntry:
        matches = _find_skill_matches(name, self.list())
        if len(matches) > 1:
            raise SkillAmbiguousError(name, matches)
        if not matches:
            raise SkillNotFoundError(f"Skill '{name}' was not found.")
        return matches[0]

    def _install_markdown(
        self,
        content: str,
        *,
        filename: str | None,
        name: str | None,
        description: str | None,
        category: str | None,
    ) -> SkillView:
        metadata, body = read_skill_markdown_text(content)
        filename_name = _filename_skill_name(filename)
        resolved_name = _clean_name(name or metadata.get("name") or filename_name, field="Skill name")
        resolved_category = _clean_optional_name(
            category if category is not None else metadata.get("category"),
            field="Skill category",
        )
        resolved_description = _skill_description(
            body,
            description=description,
            metadata_description=metadata.get("description"),
        )
        normalized_metadata = dict(metadata)
        normalized_metadata["name"] = resolved_name
        normalized_metadata["description"] = resolved_description
        if resolved_category:
            normalized_metadata["category"] = resolved_category
        elif "category" in normalized_metadata:
            normalized_metadata.pop("category", None)

        data = _format_skill_markdown(normalized_metadata, body).encode("utf-8")
        if self._explicit_limits and (
            len(data) > self.limits.max_text_file_bytes or len(data) > self.limits.max_skill_total_bytes
        ):
            raise SkillValidationError("Normalized skill exceeds storage limits.")
        return self._commit_files(
            {"SKILL.md": data},
            resolved_name, resolved_category, normalized_metadata, operation="install",
        )

    def _install_package(self, content: bytes, filename: str) -> SkillView:
        if len(content) > self.limits.max_package_bytes:
            raise SkillStoreError("Skill package is too large.")
        try:
            with ZipFile(io.BytesIO(content)) as archive:
                members = _skill_package_members(archive, self.limits if self._explicit_limits else None)
                files = {path.as_posix(): archive.read(member) for member, path in members}
                metadata, _ = read_skill_markdown_text(files["SKILL.md"].decode("utf-8"))
                name = _clean_name(metadata.get("name") or Path(filename).stem, field="Skill name")
                category = _clean_optional_name(metadata.get("category"), field="Skill category")
                if self._explicit_limits and sum(map(len, files.values())) > self.limits.max_skill_total_bytes:
                    raise SkillValidationError("Skill exceeds total byte limit.")
                return self._commit_files(files, name, category, metadata, operation="install")
        except UnicodeDecodeError as exc:
            raise SkillStoreError("SKILL.md must be UTF-8 text.") from exc
        except BadZipFile as exc:
            raise SkillStoreError("Skill package is not a valid zip file.") from exc

    def _check_write_available(self, destination: Path, qualified_name: str, overwrite: bool) -> None:
        if not overwrite:
            self._ensure_install_available(destination, qualified_name)
            return
        matches = [entry for entry in self.list() if entry.qualified_name == qualified_name]
        if matches and not any(entry.managed for entry in matches) and not self.shadow_managed:
            raise SkillPermissionError("Updating a read-only skill requires shadow_managed=True.")
        if destination.exists() and not (destination / "SKILL.md").is_file():
            raise SkillStoreError(f"Skill directory already exists: {destination}")

    def _commit_files(self, files: dict[str, bytes], name: str, category: str | None,
                      metadata: dict[str, Any], *, operation: Literal["install", "save_directory"],
                      overwrite: bool = False) -> SkillView:
        self._ensure_managed_root()
        destination = self._skill_destination(name, category)
        qualified = f"{category}/{name}" if category else name
        self._check_write_available(destination, qualified, overwrite)
        if self.write_validator is not None:
            for file_path, data in sorted(files.items()):
                try:
                    text = data.decode("utf-8") if b"\0" not in data else None
                except UnicodeDecodeError:
                    text = None
                self.write_validator(SkillWriteContext(
                    operation, qualified, None if file_path == "SKILL.md" else file_path,
                    dict(metadata), text, data if text is None else None, _media_type(data[:8192], file_path)))
        with _skill_lock(self.managed_root, qualified):
            self._check_write_available(destination, qualified, overwrite)
            with tempfile.TemporaryDirectory(prefix=".skill-save-", dir=self.managed_root) as temp:
                (Path(temp) / ".dagent-staging").touch()
                staged, backup = Path(temp) / "skill", Path(temp) / "backup"
                staged.mkdir()
                for file_path, data in files.items():
                    target = staged / file_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("wb") as stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(stream.fileno())
                destination.parent.mkdir(parents=True, exist_ok=True)
                replaced = destination.exists()
                if replaced:
                    destination.rename(backup)
                try:
                    staged.rename(destination)
                except BaseException:
                    if replaced:
                        backup.rename(destination)
                    raise
        return self._view_installed(destination)

    def _skill_destination(self, name: str, category: str | None) -> Path:
        managed_root = self.managed_root.resolve()
        base = managed_root / category if category else managed_root
        destination = (base / name).resolve()
        if not _is_relative_to(destination, managed_root):
            raise SkillStoreError("Skill destination must stay inside the managed skill root.")
        return destination

    def _ensure_install_available(self, destination: Path, qualified_name: str) -> None:
        if self.exists(qualified_name):
            raise SkillStoreError(f"Skill '{qualified_name}' collides with an existing skill.")
        if destination.exists():
            raise SkillStoreError(f"Skill directory already exists: {destination}")

    def _view_installed(self, skill_dir: Path) -> SkillView:
        resolved_dir = skill_dir.resolve()
        skill_file = (resolved_dir / "SKILL.md").resolve()
        metadata, body = read_skill_markdown(skill_file)
        skill = SkillEntry(
            name=str(metadata.get("name") or resolved_dir.name),
            description=str(metadata.get("description") or ""),
            category=_category_for(self.managed_root.resolve(), skill_file),
            skill_dir=resolved_dir,
            skill_file=skill_file,
            metadata=metadata,
            managed=True,
        )
        return self._view_entry(skill)

    def _ensure_managed_root(self) -> None:
        managed = self.managed_root.resolve()
        if not any(root.resolve() == managed for root in self.roots):
            self.roots.append(self.managed_root)


class SkillsCapabilityProvider:
    """Registers the low-risk skill discovery tools."""

    def __init__(self, skill_roots: list[str | Path] | None = None, *,
                 store: SkillStoreProtocol | None = None, read_store: SkillStoreProtocol | None = None,
                 enable_authoring: bool = False, authoring_risk: RiskLevel = "high") -> None:
        if store is not None and skill_roots is not None:
            raise ValueError("Pass either store or skill_roots.")
        self.write_store = store if store is not None else SkillStore(skill_roots)
        self.store = read_store if read_store is not None else self.write_store
        self.enable_authoring = enable_authoring
        self.authoring_risk = authoring_risk
        if enable_authoring and not isinstance(self.write_store, MutableSkillStoreProtocol):
            raise SkillStoreError("Skill authoring requires a mutable skill store.")
        _validate_risk(authoring_risk)

    def register_into(self, catalog: CapabilityCatalog) -> None:
        catalog.register(
            CapabilityDefinition(
                id="skill.list",
                kind="skill",
                description="List locally configured skills.",
                parameters={
                    "type": "object",
                    "properties": {
                        "category": {"type": "string", "description": "Optional category filter."},
                        "query": {"type": "string", "description": "Search names, descriptions, tags and formats."},
                        "kind": {"type": "string", "description": "Optional skill kind filter."},
                        "tags": {"type": "array", "items": {"type": "string"}, "description": "Require all tags."},
                        "limit": {"type": "integer", "minimum": 1, "description": "Maximum number of matches."},
                    },
                },
                policy=CapabilityPolicy(risk="low"),
                config={"roots": [str(root) for root in self.store.roots]} if isinstance(self.store, SkillStore) else {},
            ),
            self._list,
            supports_context=True,
        )
        catalog.register(
            CapabilityDefinition(
                id="skill.view",
                kind="skill",
                description=(
                    "Read a skill's SKILL.md or a linked file inside the skill directory. "
                    "If scripts are present, inspect them here and run them through the tool.shell system shell."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Skill name or category/name."},
                        "file_path": {"type": "string", "description": "Optional linked file path."},
                    },
                    "required": ["name"],
                },
                policy=CapabilityPolicy(risk="low"),
                config={"roots": [str(root) for root in self.store.roots]} if isinstance(self.store, SkillStore) else {},
            ),
            self._view,
            supports_context=True,
        )

        if self.enable_authoring:
            for binding in skill_authoring_tools(self.write_store, risk=self.authoring_risk):
                catalog.register(binding.definition, binding.handler, supports_context=True)

    def _list(
        self,
        invocation: CapabilityInvocation,
        *,
        context: Any = None,
        callbacks: Any = None,
    ) -> CapabilityResult:
        category = invocation.arguments.get("category")
        try:
            skills = _visible_skills(self.store.list(), _context_skills(context))
            arguments = dict(query=invocation.arguments.get("query"), kind=invocation.arguments.get("kind"),
                             tags=invocation.arguments.get("tags"), category=category,
                             limit=invocation.arguments.get("limit"))
            # Validate before delegating; apply scope and limit after backend ranking.
            _search_skills((), **arguments)
            if isinstance(self.store, _SearchableSkillStore):
                visible = {(entry.qualified_name, entry.skill_file) for entry in skills}
                backend_arguments = {**arguments, "limit": None}
                skills = [entry for entry in self.store.search(**backend_arguments)
                          if (entry.qualified_name, entry.skill_file) in visible][:arguments["limit"]]
            else:
                skills = _search_skills(skills, **arguments)
        except SkillStoreError as exc:
            return _failed(invocation, str(exc), _error_payload(exc))
        if category:
            skills = [skill for skill in skills if skill.category == str(category)]
        payload = {
            "skills": [skill.as_list_item() for skill in skills],
            "categories": sorted({skill.category for skill in skills if skill.category}),
            "count": len(skills),
        }
        return _completed(invocation, payload)

    def _view(
        self,
        invocation: CapabilityInvocation,
        *,
        context: Any = None,
        callbacks: Any = None,
    ) -> CapabilityResult:
        name = str(invocation.arguments.get("name", ""))
        visible_names = _context_skills(context)
        try:
            if visible_names is not None:
                visible = _visible_skills(self.store.list(), visible_names)
                matches = _find_skill_matches(name, visible)
                if not matches:
                    return _failed(
                        invocation,
                        f"Skill '{name}' is not visible.",
                        {"type": "skill_not_visible", "name": name},
                    )
                if len(matches) > 1:
                    raise SkillAmbiguousError(name, matches)
                name = matches[0].qualified_name
            view = self.store.view(
                name,
                file_path=invocation.arguments.get("file_path"),
            )
        except SkillStoreError as exc:
            return _failed(invocation, str(exc), _error_payload(exc))
        payload = view.as_payload()
        if view.content_kind == "image":
            try:
                asset = self.store.read_bytes(name, invocation.arguments["file_path"],
                                               max_bytes=current_image_policy().max_image_bytes)
                media, width, height = inspect_image(asset.data, current_image_policy())
                payload.update(media_type=media, width=width, height=height,
                               byte_length=len(asset.data), sha256=asset.sha256)
            except (ImageInputError, SkillStoreError) as exc:
                return CapabilityResult.failed(invocation, str(exc), stop_reason="ImageInputError")
            return CapabilityResult.completed(invocation, json.dumps(payload, ensure_ascii=False), value=payload,
                                               images=(ImageData.from_bytes(asset.data, media_type=media),),
                                               policy_decision=invocation.boundary.policy_decision())
        return _completed(invocation, payload)


def default_managed_skill_root() -> Path:
    return Path.home() / ".dagent" / "skills"


def default_skill_roots() -> list[Path]:
    return [Path("skills"), default_managed_skill_root()]


def scan_skill_roots(skill_roots: list[str | Path], *, managed_root: str | Path | None = None) -> list[SkillEntry]:
    entries: list[SkillEntry] = []
    seen: set[Path] = set()
    managed = Path(managed_root).resolve() if managed_root is not None else None
    for root_value in skill_roots:
        root = Path(root_value)
        for skill_file in _skill_files(root):
            resolved = skill_file.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            metadata, _body = read_skill_markdown(skill_file)
            name = str(metadata.get("name") or skill_file.parent.name)
            description = str(metadata.get("description") or "")
            skill_dir = skill_file.parent.resolve()
            entries.append(
                SkillEntry(
                    name=name,
                    description=description,
                    category=_category_for(root, skill_file),
                    skill_dir=skill_dir,
                    skill_file=resolved,
                    metadata=metadata,
                    managed=managed is not None and _is_relative_to(skill_dir, managed),
                )
            )
    return sorted(entries, key=lambda skill: (skill.category or "", skill.name, str(skill.skill_file)))


def read_skill_markdown(path: Path) -> tuple[dict[str, Any], str]:
    return read_skill_markdown_text(path.read_text(encoding="utf-8"))


def read_skill_markdown_text(text: str) -> tuple[dict[str, Any], str]:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            try:
                metadata = yaml.safe_load(parts[1]) or {}
            except yaml.YAMLError as exc:
                raise SkillStoreError("Skill frontmatter is invalid YAML.") from exc
            return metadata if isinstance(metadata, dict) else {}, parts[2].strip()
    return {}, text.strip()


def list_linked_files(skill_dir: Path) -> dict[str, list[str]]:
    linked: dict[str, list[str]] = {}
    for folder in ("references", "templates", "assets", "scripts"):
        root = skill_dir / folder
        if not root.exists():
            continue
        files = [
            path.relative_to(skill_dir).as_posix()
            for path in sorted(root.rglob("*"))
            if path.is_file()
        ]
        if files:
            linked[folder] = files
    return linked


def _skill_files(root: Path) -> list[Path]:
    if root.is_file() and root.name == "SKILL.md":
        return [root]
    if not root.exists():
        return []
    if (root / "SKILL.md").is_file():
        return [root / "SKILL.md"]
    return sorted(path for path in root.rglob("SKILL.md")
                  if path.is_file() and not any(parent.name.startswith(".skill-save-")
                      and (root / parent / ".dagent-staging").is_file()
                      for parent in path.relative_to(root).parents))


def _category_for(root: Path, skill_file: Path) -> str | None:
    try:
        rel = skill_file.parent.relative_to(root)
    except ValueError:
        return None
    parts = rel.parts
    if len(parts) >= 2:
        return parts[0]
    return None


def _find_skill_matches(name: str, skills: list[SkillEntry]) -> list[SkillEntry]:
    query = name.strip()
    matches: list[SkillEntry] = []
    for skill in skills:
        candidates = {skill.name, skill.qualified_name, skill.skill_dir.name}
        if query in candidates:
            matches.append(skill)
    return matches


def _context_skills(context: Any) -> tuple[str, ...] | None:
    value = getattr(context, "skills", None)
    if value is None:
        return None
    return tuple(str(skill) for skill in value)


def visible_skills(skills: list[SkillEntry], visible_names: tuple[str, ...] | None) -> list[SkillEntry]:
    """Resolve the visible :class:`SkillEntry` list for the given names.

    Public entry point so callers outside this module (e.g. the sandbox skill
    mount resolution in the runner) don't reach into the private helper.
    """
    return _visible_skills(skills, visible_names)


def _visible_skills(skills: list[SkillEntry], visible_names: tuple[str, ...] | None) -> list[SkillEntry]:
    if visible_names is None:
        return skills
    visible: list[SkillEntry] = []
    seen_paths: set[Path] = set()
    for name in visible_names:
        matches = _find_skill_matches(name, skills)
        if not matches:
            raise SkillNotFoundError(name)
        if len(matches) > 1:
            raise SkillAmbiguousError(name, matches)
        skill = matches[0]
        if skill.skill_file not in seen_paths:
            seen_paths.add(skill.skill_file)
            visible.append(skill)
    return visible


def _resolve_skill_file(skill: SkillEntry, file_path: str) -> Path:
    requested = Path(file_path)
    if requested.is_absolute() or ".." in requested.parts:
        raise SkillStoreError("Path traversal is not allowed for skill files.")
    target = (skill.skill_dir / requested).resolve()
    if not _is_relative_to(target, skill.skill_dir):
        raise SkillStoreError("Path traversal is not allowed for skill files.")
    if not target.is_file():
        raise SkillNotFoundError(f"Skill file '{file_path}' was not found.")
    return target


def _is_zip_install(content: bytes | str, filename: str | None) -> bool:
    return isinstance(content, bytes) and bool(filename and filename.lower().endswith(".zip"))


def _ensure_bytes(content: bytes | str) -> bytes:
    return content if isinstance(content, bytes) else content.encode("utf-8")


def _ensure_text(content: bytes | str) -> str:
    if isinstance(content, str):
        return content
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillStoreError("Skill Markdown must be UTF-8 text.") from exc


def _filename_skill_name(filename: str | None) -> str:
    if not filename:
        return ""
    return Path(filename).stem


def _skill_package_members(archive: ZipFile, limits: SkillStorageLimits | None = None) -> list[tuple[Any, Path]]:
    limits = limits or SkillStorageLimits(max_binary_file_bytes=MAX_SKILL_PACKAGE_FILE_BYTES)
    files = [member for member in archive.infolist() if not member.is_dir()]
    if len(files) > limits.max_package_files:
        raise SkillStoreError("Skill package contains too many files.")
    raw_paths: list[tuple[Any, Path]] = []
    for member in archive.infolist():
        text_path = member.filename.replace("\\", "/")
        path = Path(text_path)
        directory_depth = len(path.parts) if member.is_dir() else len(path.parts) - 1
        if directory_depth > limits.max_directory_depth:
            raise SkillStoreError(
                f"Skill package paths may contain at most {MAX_SKILL_PACKAGE_DIRECTORY_DEPTH} directories: {member.filename}"
            )
        if member.is_dir():
            continue
        file_limit = (limits.max_binary_file_bytes if any(part in {"assets", "templates"} for part in path.parts[:-1])
                      else limits.max_text_file_bytes)
        if member.file_size > file_limit:
            raise SkillStoreError(f"Skill package file is too large: {member.filename}")
        if (member.external_attr >> 16) & 0o170000 == 0o120000:
            raise SkillStoreError(f"Skill package contains a symlink: {member.filename}")
        if path.is_absolute() or not path.parts or ".." in path.parts:
            raise SkillStoreError(f"Skill package contains an unsafe path: {member.filename}")
        raw_paths.append((member, path))
    if not raw_paths:
        raise SkillStoreError("Skill package is empty.")
    wrapper_depth = 0
    for directories in zip(*(path.parts[:-1] for _member, path in raw_paths)):
        if len(set(directories)) != 1:
            break
        wrapper_depth += 1
    members = [
        (member, Path(*path.parts[wrapper_depth:]))
        for member, path in raw_paths
    ]
    if not any(path.as_posix() == "SKILL.md" for _member, path in members):
        raise SkillStoreError(
            "Skill package must contain SKILL.md at the root or inside nested single-directory wrappers."
        )
    seen: set[str] = set()
    normalized: list[tuple[Any, Path]] = []
    for member, path in members:
        key = path.as_posix()
        if key in seen:
            raise SkillStoreError(f"Skill package contains duplicate path: {key}")
        seen.add(key)
        normalized.append((member, path))
    return normalized


def _clean_name(value: Any, *, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise SkillStoreError(f"{field} is required.")
    if text in {".", ".."}:
        raise SkillStoreError(f"{field} cannot be a dot path segment.")
    if "/" in text or "\\" in text:
        raise SkillStoreError(f"{field} cannot contain path separators.")
    return text


def _clean_optional_name(value: Any, *, field: str) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text in {".", ".."}:
        raise SkillStoreError(f"{field} cannot be a dot path segment.")
    if "/" in text or "\\" in text:
        raise SkillStoreError(f"{field} cannot contain path separators.")
    return text


def _skill_description(body: str, *, description: str | None, metadata_description: Any) -> str:
    if description is not None and description.strip():
        return description.strip()
    if metadata_description:
        return str(metadata_description)
    for line in body.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped[:160]
    return ""


def _format_skill_markdown(metadata: dict[str, Any], body: str) -> str:
    frontmatter = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{frontmatter}\n---\n{body.strip()}\n"


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _error_payload(exc: SkillStoreError) -> dict[str, Any]:
    payload: dict[str, Any] = {"error": str(exc)}
    if isinstance(exc, SkillAmbiguousError):
        payload["matches"] = [match.as_list_item() for match in exc.matches]
    return payload


def _completed(invocation: CapabilityInvocation, payload: dict[str, Any]) -> CapabilityResult:
    return CapabilityResult.completed(
        invocation,
        json.dumps(payload, ensure_ascii=False),
        value=payload,
        policy_decision=invocation.boundary.policy_decision(),
    )


def _failed(invocation: CapabilityInvocation, error: str, payload: dict[str, Any]) -> CapabilityResult:
    return CapabilityResult.failed(
        invocation,
        error,
        stop_reason="skill_error",
        content=json.dumps(payload, ensure_ascii=False),
        policy_decision=invocation.boundary.policy_decision(),
    )


__all__ = [
    "SkillAmbiguousError",
    "SkillEntry",
    "SkillNotFoundError",
    "SkillPermissionError",
    "SkillStore",
    "SkillStoreError",
    "SkillView",
    "SkillsCapabilityProvider",
    "default_managed_skill_root",
    "default_skill_roots",
    "list_linked_files",
    "scan_skill_roots",
    "SkillStoreProtocol",
    "MutableSkillStoreProtocol",
    "SkillStorageLimits",
    "SkillBinaryAsset",
    "SkillWriteContext",
    "SkillWriteValidator",
    "SkillValidationError",
    "skill_authoring_tools",
    "builtin_skill_dir",
    "load_builtin_skill",
]


_LINKED_DIRS = {"references", "templates", "assets", "scripts"}
_WRITE_LOCKS: dict[Path, threading.RLock] = {}
_WRITE_LOCKS_GUARD = threading.Lock()


@contextmanager
def _skill_lock(root: Path, name: str) -> Iterator[None]:
    lock_dir = root / ".dagent-locks"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / hashlib.sha256(name.encode("utf-8")).hexdigest()
    with _WRITE_LOCKS_GUARD:
        lock = _WRITE_LOCKS.setdefault(lock_path.resolve(), threading.RLock())
    with lock, lock_path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"\0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _read_limited(path: Path, limit: int) -> bytes:
    if not stat.S_ISREG(path.stat().st_mode):
        raise SkillValidationError(f"Expected a regular file: {path.name}")
    if path.stat().st_size > limit:
        raise SkillStoreError(f"Skill file exceeds {limit} bytes: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise SkillStoreError(f"Skill file exceeds {limit} bytes: {path.name}")
    return data


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _image_media_type(head: bytes) -> str | None:
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def _media_type(head: bytes, filename: str) -> str:
    image = _image_media_type(head)
    if image:
        return image
    suffix = Path(filename).suffix.lower()
    if head.startswith(b"PK\x03\x04"):
        office = {
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }
        return office.get(suffix, "application/zip")
    return mimetypes.guess_type(filename)[0] or ("text/plain" if _text_probe(head, len(head)) else "application/octet-stream")


def _text_probe(head: bytes, size: int) -> bool:
    if b"\0" in head:
        return False
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head, final=size <= len(head))
    except UnicodeDecodeError:
        return False
    return True


def _validate_asset(file_path: str, data: bytes, limits: SkillStorageLimits) -> None:
    folder = Path(file_path).parts[0]
    if folder in {"SKILL.md", "references", "scripts"}:
        if b"\0" in data:
            raise SkillValidationError(f"Expected UTF-8 text: {file_path}")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SkillValidationError(f"Expected UTF-8 text: {file_path}") from exc
    elif folder == "assets" and (_image_media_type(data) or Path(file_path).suffix.lower() in
                                  {".png", ".jpg", ".jpeg", ".webp", ".gif"}):
        try:
            inspect_image(data, current_image_policy())
        except ImageInputError as exc:
            raise SkillValidationError(str(exc)) from exc
    elif folder == "templates" and data.startswith(b"PK\x03\x04"):
        try:
            with ZipFile(io.BytesIO(data)) as archive:
                members = archive.infolist()
                if len(members) > limits.max_nested_archive_entries:
                    raise SkillValidationError("Template archive has too many entries.")
                total = 0
                for member in members:
                    path = Path(member.filename.replace("\\", "/"))
                    if path.is_absolute() or ".." in path.parts or (member.external_attr >> 16) & 0o170000 == 0o120000:
                        raise SkillValidationError("Template archive contains an unsafe path.")
                    total += member.file_size
                    if total > limits.max_nested_archive_uncompressed_bytes:
                        raise SkillValidationError("Template archive is too large when uncompressed.")
                    if member.file_size and (member.compress_size == 0 or
                        (member.file_size >= 64 * 1024 and member.file_size > member.compress_size * 100)):
                        raise SkillValidationError("Template archive compression ratio is too large.")
        except BadZipFile as exc:
            raise SkillValidationError("Template is not a valid ZIP/OOXML container.") from exc


def _search_skills(skills: Sequence[SkillEntry], *, query: str | None = None, kind: str | None = None,
                   tags: list[str] | None = None, limit: int | None = None,
                   category: str | None = None) -> list[SkillEntry]:
    if limit is not None and (type(limit) is not int or limit < 1):
        raise SkillStoreError("limit must be a positive integer.")
    if query is not None and not isinstance(query, str):
        raise SkillStoreError("query must be a string.")
    if kind is not None and not isinstance(kind, str):
        raise SkillStoreError("kind must be a string.")
    if tags is not None and (not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)):
        raise SkillStoreError("tags must be a list of strings.")
    words = (query or "").casefold().split()
    ranked = []
    for entry in skills:
        if category and entry.category != str(category):
            continue
        if kind is not None and entry.metadata.get("kind") != kind:
            continue
        entry_tags = entry.metadata.get("tags", [])
        entry_tags = [entry_tags] if isinstance(entry_tags, str) else entry_tags
        if tags and (not isinstance(entry_tags, list) or not set(tags).issubset(entry_tags)):
            continue
        haystack = " ".join([entry.name, entry.qualified_name, entry.description, entry.category or "",
                              str(entry_tags), str(entry.metadata.get("formats", []))]).casefold()
        if not all(word in haystack for word in words):
            continue
        score = sum(4 if word in entry.qualified_name.casefold() else 1 for word in words)
        ranked.append((-score, entry.qualified_name, str(entry.skill_file), entry))
    if words:
        ranked.sort(key=lambda item: item[:3])
    return [item[3] for item in ranked][:limit]


@runtime_checkable
class _SearchableSkillStore(Protocol):
    def search(self, *, query: str | None = None, kind: str | None = None,
               tags: list[str] | None = None, limit: int | None = None,
               category: str | None = None) -> list[SkillEntry]: ...


class _FallbackSkillStoreView:
    """Read-only primary/fallback view; writes remain owned by the primary store."""

    def __init__(self, primary: SkillStoreProtocol, fallback: SkillStoreProtocol, *, shadow_names: bool = True) -> None:
        self.primary, self.fallback, self.shadow_names = primary, fallback, shadow_names

    def list(self) -> list[SkillEntry]:
        primary = self.primary.list()
        qualified = {entry.qualified_name for entry in primary}
        names = {entry.name for entry in primary} if self.shadow_names else set()
        return [*primary, *(entry for entry in self.fallback.list()
                            if entry.qualified_name not in qualified and entry.name not in names)]

    def search(self, *, query: str | None = None, kind: str | None = None,
               tags: list[str] | None = None, limit: int | None = None,
               category: str | None = None) -> list[SkillEntry]:
        arguments = dict(query=query, kind=kind, tags=tags, limit=None, category=category)
        _search_skills((), **{**arguments, "limit": limit})
        visible = {(entry.qualified_name, entry.skill_file) for entry in self.list()}
        results = []
        seen = set()
        for store in (self.primary, self.fallback):
            matches = (store.search(**arguments) if isinstance(store, _SearchableSkillStore)
                       else _search_skills(store.list(), **arguments))
            for entry in matches:
                key = (entry.qualified_name, entry.skill_file)
                if key in visible and key not in seen:
                    seen.add(key)
                    results.append(entry)
        return results[:limit]

    def _owner(self, name: str) -> tuple[SkillStoreProtocol, str]:
        matches = _find_skill_matches(name, self.list())
        if len(matches) > 1:
            raise SkillAmbiguousError(name, matches)
        if not matches:
            raise SkillNotFoundError(f"Skill '{name}' was not found.")
        entry = matches[0]
        owner = self.primary if any(item.skill_file == entry.skill_file for item in self.primary.list()) else self.fallback
        return owner, entry.qualified_name

    def view(self, name: str, file_path: str | None = None) -> SkillView:
        owner, name = self._owner(name)
        return owner.view(name, file_path)

    def read_bytes(self, name: str, file_path: str, *, max_bytes: int | None = None) -> SkillBinaryAsset:
        owner, name = self._owner(name)
        return owner.read_bytes(name, file_path, max_bytes=max_bytes)

    def exists(self, qualified_name: str) -> bool:
        return any(entry.qualified_name == qualified_name for entry in self.list())


def builtin_skill_dir(name: str) -> Path:
    """Return a public bundled skill directory."""
    if name != "skill-creator":
        raise SkillNotFoundError(f"Built-in skill '{name}' was not found.")
    return Path(__file__).resolve().parent.parent / "resources" / "skills" / name


def load_builtin_skill(name: str) -> SkillView:
    return SkillStore([builtin_skill_dir(name)]).view(name)


def _validate_risk(risk: str) -> None:
    if risk not in {"low", "medium", "high"}:
        raise ValueError("risk must be low, medium or high.")


def skill_authoring_tools(store: MutableSkillStoreProtocol | None = None, *,
                          save_root: str | Path | None = None,
                          read_roots: Sequence[str | Path] | None = None,
                          shadow_managed: bool | None = None, risk: RiskLevel = "high",
                          limits: SkillStorageLimits | None = None,
                          write_validator: SkillWriteValidator | None = None) -> tuple[CapabilityBinding, ...]:
    """Create the opt-in skill.save binding for an explicit mutable store or save root."""
    _validate_risk(risk)
    if store is not None:
        if any(value is not None for value in (save_root, read_roots, shadow_managed, limits, write_validator)):
            raise ValueError("store cannot be combined with local skill store configuration.")
        if not isinstance(store, MutableSkillStoreProtocol):
            raise SkillStoreError("Skill authoring requires a mutable store.")
    else:
        if save_root is None:
            raise ValueError("Pass store or save_root for skill authoring.")
        store = SkillStore([*(read_roots or ()), save_root], managed_root=save_root, limits=limits,
                           write_validator=write_validator,
                           shadow_managed=bool(read_roots) if shadow_managed is None else shadow_managed)

    def save(invocation: CapabilityInvocation, *, context: Any = None, callbacks: Any = None) -> CapabilityResult:
        try:
            workspace = getattr(context, "workspace_path", None) or _WORKSPACE_ROOT.get()
            if workspace is None:
                raise SkillStoreError("skill.save requires an active workspace.")
            workspace = Path(workspace).resolve()
            value = invocation.arguments.get("source_dir")
            if not isinstance(value, str) or not value:
                raise SkillValidationError("source_dir must be a nonempty string.")
            candidate = workspace / value
            resolved = candidate.resolve()
            if not _is_relative_to(resolved, workspace):
                raise SkillPermissionError("Skill source must stay inside the workspace.")
            try:
                lexical = candidate.relative_to(workspace)
            except ValueError as exc:
                raise SkillPermissionError("Skill source must stay inside the workspace.") from exc
            current = workspace
            for part in lexical.parts:
                current /= part
                if current.is_symlink():
                    raise SkillPermissionError("Skill source cannot contain symlinks.")
            enforce_path_allowed(candidate, invocation.boundary, workspace)
            paths = RuntimePaths.current(workspace, getattr(context, "runtime_directory", None))
            if paths.is_runtime_path(candidate) or any(
                _is_relative_to(resolved, root) or _is_relative_to(root, resolved)
                for root in (paths.logical_root, paths.root)
            ):
                raise SkillPermissionError("Skill source must not contain or enter runtime storage.")
            name = invocation.arguments.get("name")
            category = invocation.arguments.get("category")
            overwrite = invocation.arguments.get("overwrite", False)
            if type(overwrite) is not bool:
                raise SkillValidationError("overwrite must be a boolean.")
            if any(value is not None and not isinstance(value, str) for value in (name, category)):
                raise SkillValidationError("name and category must be strings.")
            if overwrite and _context_skills(context) is not None:
                metadata, _ = read_skill_markdown(resolved / "SKILL.md")
                resolved_name = _clean_name(name or metadata.get("name"), field="Skill name")
                resolved_category = _clean_optional_name(category if category is not None else metadata.get("category"),
                                                         field="Skill category")
                qualified = f"{resolved_category}/{resolved_name}" if resolved_category else resolved_name
                existing = [entry for entry in store.list() if entry.qualified_name == qualified]
                if existing and not any(_find_skill_matches(visible, existing) for visible in _context_skills(context) or ()):
                    raise SkillPermissionError(f"Skill '{qualified}' is not visible for updates.")
            view = store.save_directory(resolved, name=name, category=category, overwrite=overwrite)
            return _completed(invocation, view.as_payload())
        except (SkillStoreError, OSError, PermissionError) as exc:
            return _failed(invocation, str(exc), {"error": str(exc)})

    definition = CapabilityDefinition(
        id="skill.save", kind="skill", policy=CapabilityPolicy(risk=risk), parallel_safe=False,
        description=("Validate and save a prepared workspace skill directory into managed skill storage. "
                     "Read the 'skill-creator' skill first when available. Set overwrite=true to update a skill."),
        parameters={"type": "object", "properties": {
            "source_dir": {"type": "string", "description": "Workspace skill directory containing SKILL.md."},
            "name": {"type": "string", "description": "Optional skill name override."},
            "category": {"type": "string", "description": "Optional category override; empty clears category."},
            "overwrite": {"type": "boolean", "default": False, "description": "Update an existing managed skill."},
        }, "required": ["source_dir"], "additionalProperties": False},
    )
    return (CapabilityBinding(definition, save, supports_context=True),)

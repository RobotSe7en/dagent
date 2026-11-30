"""Immutable, workspace-relative binary content identities."""

from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def validate_relative_path(value: str, *, label: str) -> None:
    posix, windows = PurePosixPath(value), PureWindowsPath(value)
    if (posix.is_absolute() or windows.is_absolute() or windows.drive
            or any(part in {"", ".", ".."} for part in posix.parts)
            or any(part in {"", ".", ".."} for part in windows.parts)):
        raise ValueError(f"{label} path must be workspace-relative and traversal-free.")


class ContentReference(BaseModel):
    """Workspace-relative content; a digest is mandatory for immutable images."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    type: Literal["dagent_content_reference"] = "dagent_content_reference"
    path: str = Field(min_length=1)
    media_type: str = "application/octet-stream"
    byte_length: int = Field(ge=0)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    preview: str = ""

    @model_validator(mode="after")
    def validate_path(self):
        validate_relative_path(self.path, label="Content reference")
        return self

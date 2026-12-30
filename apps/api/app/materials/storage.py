"""Private material files. The materials router is their only public entry point."""

import codecs
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, Literal

from pydantic import BaseModel, Field

from app.core.media import private_root

FileKind = Literal["pdf", "markdown", "video"]

TYPES: dict[FileKind, tuple[str, str, int]] = {
    "pdf": (".pdf", "application/pdf", 64),
    "markdown": (".md", "text/plain", 2),
    "video": (".mp4", "video/mp4", 1024),
}
ALLOWED_FILES: dict[str, set[FileKind]] = {
    "link": set(),
    "pdf": {"pdf"},
    "document": {"markdown", "pdf"},
    "video_course": {"video", "pdf"},
}
S3_PREFIX = "materials/"


class CardsLink(BaseModel):
    """Word-card sets of a course unit shown under a text (Vocabulary Database topics, 13.12.2026).
    The cards stay in the course: the sets are found by course and unit title and by the
    cards blocks' titles (`instruction`), in this order — nothing is copied."""

    course: str = Field(min_length=1, max_length=200)
    unit: str = Field(min_length=1, max_length=200)
    sets: list[str] = Field(default_factory=list, max_length=100)


class MaterialFile(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    kind: FileKind
    title: str = Field(min_length=1, max_length=200)
    name: str
    storage: Literal["local", "s3"] = "local"
    cards: CardsLink | None = None


class InvalidMaterialFile(ValueError):
    pass


def materials_root() -> Path:
    directory = private_root() / "materials"
    directory.mkdir(exist_ok=True)
    return directory


def store(stream: BinaryIO, kind: FileKind) -> str:
    """Validate and copy without buffering a whole file. Publish the immutable blob atomically."""
    suffix, _, limit_mb = TYPES[kind]
    root = materials_root()
    digest = hashlib.sha256()
    decoder = codecs.getincrementaldecoder("utf-8-sig")() if kind == "markdown" else None
    size = 0
    path: Path | None = None
    try:
        with NamedTemporaryFile(dir=root, delete=False) as dest:
            path = Path(dest.name)
            while chunk := stream.read(1024 * 1024):
                if size == 0 and (
                    (kind == "pdf" and not chunk.startswith(b"%PDF-"))
                    or (kind == "video" and chunk[4:8] != b"ftyp")
                ):
                    raise InvalidMaterialFile("invalid_material_file")
                size += len(chunk)
                if size > limit_mb * 1024 * 1024:
                    raise InvalidMaterialFile("file_too_large")
                if decoder:
                    decoder.decode(chunk)
                    if b"\0" in chunk:
                        raise InvalidMaterialFile("invalid_material_file")
                digest.update(chunk)
                dest.write(chunk)
            if not size:
                raise InvalidMaterialFile("invalid_material_file")
            if decoder:
                decoder.decode(b"", final=True)
        name = f"{digest.hexdigest()}{suffix}"
        if not (root / name).is_file():
            os.replace(path, root / name)
        return name
    except UnicodeError as exc:
        raise InvalidMaterialFile("invalid_material_file") from exc
    finally:
        if path is not None:
            path.unlink(missing_ok=True)

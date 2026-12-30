"""Import a material catalogue and its local files from a manifest."""

import io
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit
from zipfile import ZipFile

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.materials import storage
from app.materials.router import MaterialIn
from app.models import Exam, Material


class ImportFile(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    kind: storage.FileKind
    title: str = Field(min_length=1, max_length=200)
    path: str | None = None
    s3_name: str | None = None
    cards: storage.CardsLink | None = None

    @model_validator(mode="after")
    def _source(self) -> Self:
        if bool(self.path) == bool(self.s3_name):
            raise ValueError("specify one of path or s3_name")
        if self.s3_name and (
            self.kind != "video"
            or not re.fullmatch(r"[^/\\:\x00-\x1f]{1,190}\.mp4", self.s3_name, re.IGNORECASE)
        ):
            raise ValueError("s3_name must be a single MP4 filename")
        return self


class Entry(MaterialIn):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,99}$")
    files: list[ImportFile] = Field(default_factory=list)

    @model_validator(mode="after")
    def _files(self) -> Self:
        if len({f.key for f in self.files}) != len(self.files):
            raise ValueError("duplicate file key")
        if any(f.kind not in storage.ALLOWED_FILES[self.kind] for f in self.files):
            raise ValueError("file type does not match the material")
        return self


class Manifest(BaseModel):
    materials: list[Entry]

    @model_validator(mode="after")
    def _keys(self) -> Self:
        if len({m.key for m in self.materials}) != len(self.materials):
            raise ValueError("duplicate material key")
        return self


class DocumentText(HTMLParser):
    """Keep the text and table row boundaries. Emit no HTML or external assets."""

    SKIP = {"head", "script", "style", "template", "svg", "iframe"}
    PARAGRAPHS = {"h1", "h2", "h3", "h4", "p", "div", "section", "table"}

    def __init__(self) -> None:
        super().__init__()
        self.omitted: list[str] = []
        self.parts: list[str] = []
        self.in_cell = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.omitted.append(tag)
        if self.omitted:
            return
        if tag in {"td", "th"}:
            self.in_cell = True
        if tag in {"h1", "h2", "h3", "h4"} and not self.in_cell:
            # a Markdown heading, so the document keeps its sections (h1 → «##», h2 → «###» …)
            self.parts.append("\n\n" + "#" * min(int(tag[1]) + 1, 4) + " ")
        if tag == "li":
            self.parts.append("\n- ")
        if tag == "br":
            self.parts.append(" " if self.in_cell else "\n")

    def handle_endtag(self, tag):
        if self.omitted:
            if tag == self.omitted[-1]:
                self.omitted.pop()
            return
        if tag in {"td", "th"}:
            self.in_cell = False
            self.parts.append(" | ")
        if tag == "tr":
            self.parts.append("\n")
        if tag in self.PARAGRAPHS or tag in {"ul", "ol"}:
            self.parts.append(" " if self.in_cell else "\n\n")

    def handle_data(self, data):
        if self.omitted or not data.strip():
            return
        self.parts.append(re.sub(r"\s+", " ", data))

    def text(self) -> bytes:
        plain = "\n".join(line.rstrip(" |") for line in "".join(self.parts).splitlines())
        return re.sub(r"\n{3,}", "\n\n", plain).strip().encode()


def _read_google_export(path: Path) -> bytes:
    with ZipFile(path) as archive:
        pages = [
            member for member in archive.infolist() if member.filename.lower().endswith((".html", ".htm"))
        ]
        if len(pages) != 1 or pages[0].file_size > 16 * 1024 * 1024:
            raise ValueError(f"{path.name}: expected one HTML file up to 16 MB")
        parser = DocumentText()
        parser.feed(archive.read(pages[0]).decode("utf-8-sig"))
        parser.close()
        return parser.text()


def _asset(root: Path, item: ImportFile) -> dict:
    if item.s3_name:
        return storage.MaterialFile(
            key=item.key, kind=item.kind, title=item.title, name=item.s3_name, storage="s3",
        ).model_dump()
    path = (root / (item.path or "")).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"source unavailable inside the import directory: {item.path}")
    if item.kind == "markdown" and path.name.lower().endswith(".html.zip"):
        name = storage.store(io.BytesIO(_read_google_export(path)), item.kind)
    else:
        if path.suffix.lower() != storage.TYPES[item.kind][0]:
            raise ValueError(f"unexpected file extension: {item.path}")
        with path.open("rb") as stream:
            name = storage.store(stream, item.kind)
    return storage.MaterialFile(
        key=item.key, kind=item.kind, title=item.title, name=name, cards=item.cards,
    ).model_dump(exclude_none=True)


def _url_key(url: str) -> tuple[str, str] | None:
    if not url:
        return None
    parsed = urlsplit(url)
    path = parsed.path.rstrip("/")
    if parsed.hostname in {"drive.google.com", "docs.google.com"}:
        path = re.sub(r"/(?:view|edit)$", "", path)
    return parsed.hostname or "", path


async def import_materials(db: AsyncSession, folder: Path, manifest_file: Path) -> tuple[int, int]:
    root = folder.resolve(strict=True)
    manifest = Manifest.model_validate_json(manifest_file.read_bytes())
    current = list((await db.scalars(select(Material).order_by(Material.position, Material.id))).all())
    by_key = {material.import_key: material for material in current if material.import_key}
    position = max((material.position for material in current), default=0)
    created = updated = 0
    for entry in manifest.materials:
        data = entry.model_dump(exclude={"key", "files"})
        material = by_key.get(entry.key)
        old_url = _url_key(entry.url)
        if material is None and old_url:
            candidates = [
                m for m in current if m.import_key is None
                and m.exam_code in (entry.exam_code, None) and _url_key(m.url) == old_url
            ]
            exact = [m for m in candidates if m.exam_code == entry.exam_code] or candidates
            if len(exact) > 1:
                raise ValueError(f"multiple existing materials match {entry.key}")
            material = exact[0] if exact else None
        files = [_asset(root, asset) for asset in entry.files]
        if material is None:
            if entry.exam_code and await db.get(Exam, entry.exam_code) is None:
                raise ValueError(f"unknown exam: {entry.exam_code}")
            position += 1
            material = Material(**data, position=position, import_key=entry.key, files=files)
            db.add(material)
            created += 1
        else:
            # Existing catalogue visibility and position belong to the master.
            for name in ("title", "description", "kind", "section", "topic", "webinar_date", "url"):
                setattr(material, name, data[name])
            material.import_key = entry.key
            material.files = files
            updated += 1
    await db.commit()
    return created, updated

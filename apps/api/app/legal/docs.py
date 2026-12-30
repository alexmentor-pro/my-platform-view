"""Legal documents on the site (README 10.3): anyone reads the current or an earlier edition;
the master keeps a draft and publishes new editions. Published editions are never changed."""

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.audit import audit
from app.auth.deps import DB, Master
from app.legal import CONSENT_DOCS, DOCS, consent_editions, current_edition, next_version, normalize
from app.models import LegalDoc, LegalDraft, User

router = APIRouter(tags=["legal"])

MAX_TEXT = 200_000
KIND_OF = {doc: kind for kind, doc in CONSENT_DOCS.items()}  # consent document → consent kind


def _doc(doc: str) -> str:
    if doc not in DOCS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return doc


# ── public ────────────────────────────────────────────────────────────────


class EditionOut(BaseModel):
    doc: str
    title: str
    version: str
    text: str
    published_at: datetime
    current: bool


@router.get("/legal/{doc}", response_model=EditionOut)
async def read_doc(doc: str, db: DB, version: str | None = None):
    """The current edition, or `?version=` for an earlier one. No sign-in needed."""
    _doc(doc)
    cur = await current_edition(db, doc)
    ed = cur
    if version is not None and (cur is None or cur.version != version):
        ed = await db.scalar(select(LegalDoc).where(LegalDoc.doc == doc, LegalDoc.version == version))
    if ed is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return EditionOut(
        doc=doc, title=DOCS[doc], version=ed.version, text=ed.text, published_at=ed.published_at,
        current=cur is not None and ed.id == cur.id,
    )


# ── the master ────────────────────────────────────────────────────────────


class DocSummary(BaseModel):
    doc: str
    title: str
    version: str | None
    published_at: datetime | None
    editions: int
    draft: bool
    consent_kind: str | None  # student | parent for consent documents


class EditionMeta(BaseModel):
    version: str
    published_at: datetime
    published_by: str  # "" for the first edition (migration)
    reconsent: bool
    current: bool


class DraftOut(BaseModel):
    text: str
    updated_at: datetime


class DocAdmin(BaseModel):
    doc: str
    title: str
    consent_kind: str | None
    consent_version: str | None  # consents to this edition or later count
    text: str  # the current edition
    version: str | None
    next_version: str  # what a publication today would be called
    editions: list[EditionMeta]  # newest first
    draft: DraftOut | None


class DraftIn(BaseModel):
    text: str = Field(max_length=MAX_TEXT)


class PublishIn(BaseModel):
    text: str = Field(max_length=MAX_TEXT)
    # consent documents only: ask everyone to agree again. Required for them, ignored for others.
    reconsent: bool | None = None


@router.get("/legal-docs", response_model=list[DocSummary])
async def list_docs(db: DB, user: Master):
    out = []
    drafts = set(await db.scalars(select(LegalDraft.doc)))
    for doc, title in DOCS.items():
        eds = list(await db.scalars(select(LegalDoc).where(LegalDoc.doc == doc).order_by(LegalDoc.id)))
        last = eds[-1] if eds else None
        out.append(
            DocSummary(
                doc=doc, title=title, version=last.version if last else None,
                published_at=last.published_at if last else None, editions=len(eds),
                draft=doc in drafts, consent_kind=KIND_OF.get(doc),
            )
        )
    return out


async def _admin(db, doc: str) -> DocAdmin:
    rows = (
        await db.execute(
            select(LegalDoc, User.full_name)
            .outerjoin(User, User.id == LegalDoc.published_by)
            .where(LegalDoc.doc == doc)
            .order_by(LegalDoc.id.desc())
        )
    ).all()
    cur = rows[0][0] if rows else None
    draft = await db.get(LegalDraft, doc)
    kind = KIND_OF.get(doc)
    consent_version = None
    if kind:
        _, valid = await consent_editions(db, kind)
        # the oldest edition whose consents still count
        consent_version = next((e.version for e, _ in reversed(rows) if e.version in valid), None)
    return DocAdmin(
        doc=doc,
        title=DOCS[doc],
        consent_kind=kind,
        consent_version=consent_version,
        text=cur.text if cur else "",
        version=cur.version if cur else None,
        next_version=await next_version(db, doc),
        editions=[
            EditionMeta(
                version=e.version, published_at=e.published_at, published_by=name or "",
                reconsent=e.reconsent, current=cur is not None and e.id == cur.id,
            )
            for e, name in rows
        ],
        draft=DraftOut(text=draft.text, updated_at=draft.updated_at) if draft else None,
    )


@router.get("/legal-docs/{doc}", response_model=DocAdmin)
async def doc_admin(doc: str, db: DB, user: Master):
    return await _admin(db, _doc(doc))


@router.put("/legal-docs/{doc}/draft", response_model=DraftOut)
async def save_draft(doc: str, data: DraftIn, db: DB, user: Master):
    _doc(doc)
    draft = await db.get(LegalDraft, doc)
    if draft is None:
        draft = LegalDraft(doc=doc, text=data.text, updated_by=user.id)
        db.add(draft)
    else:
        draft.text, draft.updated_by = data.text, user.id
    await db.commit()
    await db.refresh(draft)
    return DraftOut(text=draft.text, updated_at=draft.updated_at)


@router.delete("/legal-docs/{doc}/draft", status_code=204)
async def drop_draft(doc: str, db: DB, user: Master):
    _doc(doc)
    await db.execute(delete(LegalDraft).where(LegalDraft.doc == doc))
    await db.commit()


@router.post("/legal-docs/{doc}/publish", response_model=DocAdmin)
async def publish(doc: str, data: PublishIn, db: DB, user: Master):
    """A new edition, dated today (Moscow). For a consent document the master decides whether
    everyone must agree again; the offer and the policy never reset consents."""
    _doc(doc)
    text = normalize(data.text)
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "legal_text_empty")
    is_consent = doc in KIND_OF
    if is_consent and data.reconsent is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "reconsent_choice_required")
    cur = await current_edition(db, doc)
    if cur is not None and cur.text == text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "legal_text_unchanged")
    version = await next_version(db, doc)
    reconsent = bool(is_consent and data.reconsent)
    ed = LegalDoc(doc=doc, version=version, text=text, reconsent=reconsent, published_by=user.id)
    db.add(ed)
    await db.execute(delete(LegalDraft).where(LegalDraft.doc == doc))
    try:
        await db.flush()
        audit(db, user, "legal_published", "legal_doc", ed.id, doc=doc, version=version, reconsent=reconsent)
        await db.commit()
    except IntegrityError as e:  # the same edition published twice at once
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "legal_edition_conflict") from e
    return await _admin(db, doc)

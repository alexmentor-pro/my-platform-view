"""Student's own consent, the parent link for minors, and what the teacher sees (README 10.3)."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.audit import audit
from app.auth.deps import DB, CurrentUser, Staff
from app.auth.router import _aware, _take_token
from app.core.config import get_settings
from app.core.security import new_token, token_hash
from app.legal import CONSENT_DOCS, consent_editions, current_edition, has_consent
from app.models import Consent, LoginToken, Role, StudentProfile, User
from app.people.scope import not_found, scope_students

router = APIRouter(tags=["legal"])

PARENT_LINK_DAYS = 30


def _ua(request: Request) -> str:
    return (request.headers.get("user-agent") or "")[:300]


# ── the student ───────────────────────────────────────────────────────────


class MyConsentOut(BaseModel):
    needed: bool
    version: str  # the edition of the consent to accept now
    renewal: bool = False  # agreed to an earlier edition; a new one asks again


class AcceptIn(BaseModel):
    accept: bool
    version: str | None = None  # the edition the person read; must still be the current one


async def _edition_to_accept(db, kind: str, seen: str | None) -> str:
    """The current edition of the consent document; 409 if the person read another one."""
    ed = await current_edition(db, CONSENT_DOCS[kind])
    if ed is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "legal_doc_missing")
    if seen is not None and seen != ed.version:
        raise HTTPException(status.HTTP_409_CONFLICT, "legal_edition_changed")
    return ed.version


@router.get("/my/consent", response_model=MyConsentOut)
async def my_consent(db: DB, user: CurrentUser):
    version, _ = await consent_editions(db, "student")
    if user.role != Role.student:
        return MyConsentOut(needed=False, version=version or "")
    if await has_consent(db, user.id):
        return MyConsentOut(needed=False, version=version or "")
    earlier = await db.scalar(
        select(Consent.id).where(Consent.student_id == user.id, Consent.kind == "student").limit(1)
    )
    return MyConsentOut(needed=True, version=version or "", renewal=earlier is not None)


@router.post("/my/consent", response_model=MyConsentOut)
async def give_my_consent(data: AcceptIn, request: Request, db: DB, user: CurrentUser):
    if user.role != Role.student:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    if not data.accept:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "consent_required")
    version = await _edition_to_accept(db, "student", data.version)
    if not await has_consent(db, user.id):
        db.add(Consent(student_id=user.id, kind="student", version=version, user_agent=_ua(request)))
        audit(db, user, "consent_given", "student", user.id, version=version)
        await db.commit()
    return MyConsentOut(needed=False, version=version)


# ── the teacher: status and a link for the parent ─────────────────────────


class ConsentRow(BaseModel):
    kind: str
    version: str
    given_by: str
    recording: bool
    given_at: datetime
    current: bool  # still valid: no edition asking again was published after it


class ConsentsOut(BaseModel):
    student_version: str  # current editions of the consent documents
    parent_version: str
    items: list[ConsentRow]


class ParentLinkOut(BaseModel):
    url: str
    expires_at: datetime


async def _student(db, user, student_id: int) -> User:
    stmt = select(User, StudentProfile).join(StudentProfile, StudentProfile.user_id == User.id)
    row = (await db.execute(scope_students(stmt.where(User.id == student_id), user))).first()
    if row is None:
        raise not_found()
    return row[0]


@router.get("/students/{student_id}/consents", response_model=ConsentsOut)
async def student_consents(student_id: int, db: DB, user: Staff):
    await _student(db, user, student_id)
    rows = (
        await db.execute(
            select(Consent).where(Consent.student_id == student_id).order_by(Consent.given_at.desc())
        )
    ).scalars()
    editions = {kind: await consent_editions(db, kind) for kind in CONSENT_DOCS}
    return ConsentsOut(
        student_version=editions["student"][0] or "",
        parent_version=editions["parent"][0] or "",
        items=[
            ConsentRow(
                kind=c.kind,
                version=c.version,
                given_by=c.given_by,
                recording=c.recording,
                given_at=c.given_at,
                current=c.version in editions[c.kind][1],
            )
            for c in rows
        ],
    )


@router.post("/students/{student_id}/parent-link", response_model=ParentLinkOut)
async def parent_link(student_id: int, db: DB, user: Staff):
    """One-time link for the parent of a minor; a new link cancels the previous one."""
    st = await _student(db, user, student_id)
    if not st.is_active:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "student_archived")
    now = datetime.now(UTC)
    await db.execute(
        update(LoginToken)
        .where(LoginToken.user_id == st.id, LoginToken.kind == "parent", LoginToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw = new_token()
    expires = now + timedelta(days=PARENT_LINK_DAYS)
    db.add(
        LoginToken(
            token_hash=token_hash(raw), user_id=st.id, kind="parent", created_by=user.id, expires_at=expires
        )
    )
    audit(db, user, "parent_link_issued", "student", st.id)
    await db.commit()
    return ParentLinkOut(url=f"{get_settings().public_url}/parent/{raw}", expires_at=expires)


# ── the parent (no account) ───────────────────────────────────────────────


class ParentInfo(BaseModel):
    student_name: str
    version: str


class ParentIn(BaseModel):
    parent_name: str = Field(min_length=5, max_length=200)
    accept: bool
    recording: bool = False
    version: str | None = None  # the edition the parent read


async def _parent_token(db, raw: str) -> LoginToken:
    tok = await db.get(LoginToken, token_hash(raw))
    if tok is None or tok.kind != "parent":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    if tok.used_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_used")
    if _aware(tok.expires_at) < datetime.now(UTC):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_expired")
    return tok


@router.get("/parent-consent/{token}", response_model=ParentInfo)
async def parent_consent_info(token: str, db: DB):
    tok = await _parent_token(db, token)
    st = await db.get(User, tok.user_id)
    if st is None or not st.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    version, _ = await consent_editions(db, "parent")
    return ParentInfo(student_name=st.full_name, version=version or "")


@router.post("/parent-consent/{token}", status_code=204)
async def give_parent_consent(token: str, data: ParentIn, request: Request, db: DB):
    if not data.accept:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "consent_required")
    await _parent_token(db, token)  # link errors come first
    version = await _edition_to_accept(db, "parent", data.version)
    tok = await _take_token(db, token, "parent")
    st = await db.get(User, tok.user_id)
    if st is None or not st.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    db.add(
        Consent(
            student_id=st.id,
            kind="parent",
            version=version,
            given_by=data.parent_name.strip(),
            recording=data.recording,
            user_agent=_ua(request),
        )
    )
    prof = await db.get(StudentProfile, st.id)
    if data.recording and prof is not None:
        prof.recording_consent = True
    audit(db, None, "parent_consent_given", "student", st.id, recording=data.recording, version=version)
    await db.commit()

"""Bots' data: the bridge's push endpoint and the master's controls (stage 11)."""

import hashlib
import hmac
import json
import time
import zlib
from datetime import date

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select

from app import botsync
from app.audit import audit
from app.auth.deps import DB, Master
from app.botsync import messages
from app.core.config import get_settings
from app.models import BotMessage, User

router = APIRouter(tags=["botsync"])

MAX_BODY = 20 * 1024 * 1024  # compressed
MAX_JSON = 80 * 1024 * 1024  # after gunzip
MAX_SKEW = 300  # seconds between the bridge's clock and ours


def _unzip(body: bytes) -> bytes:
    if body[:2] != b"\x1f\x8b":
        return body
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = d.decompress(body, MAX_JSON)
    except zlib.error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "bad_gzip") from None
    if d.unconsumed_tail:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "too_large")
    return out


async def _signed_json(request: Request):
    """Body of a bridge call. Signed: X-Botsync-Signature = HMAC-SHA256(secret, "<time>." + body),
    X-Botsync-Time = unix seconds (±5 minutes). The body is JSON, optionally gzip-compressed."""
    secret = get_settings().botsync_secret
    if not secret:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    ts = request.headers.get("x-botsync-time", "")
    sig = request.headers.get("x-botsync-signature", "")
    if not ts.isdigit() or abs(time.time() - int(ts)) > MAX_SKEW:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_signature")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "too_large")
    expected = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad_signature")
    try:
        return json.loads(_unzip(body))
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_json") from None


@router.post("/internal/botsync")
async def receive(request: Request, db: DB):
    """Push of the bots' tables from bot-bridge (every 5 minutes)."""
    payload = await _signed_json(request)
    try:
        return await botsync.ingest(db, payload)
    except (ValueError, botsync.PayloadError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)[:100] or "bad_payload") from None


@router.post("/internal/botsync/outbox")
async def outbox(request: Request, db: DB):
    """bot-bridge, every minute: {"results": [{id, ok, error}]} for what it sent last time →
    the messages to send now (invites, sign-in links). The bridge checks and words them itself."""
    payload = await _signed_json(request)
    results = payload.get("results") if isinstance(payload, dict) else None
    done = await messages.report(db, results if isinstance(results, list) else [])
    out = await messages.take(db)
    await db.commit()
    return {"reported": done, "messages": out}


@router.get("/internal/botsync/health")
async def health(db: DB):
    """For the watchdog: when the bridge pushed last. Tells nothing about the data."""
    st = await botsync.state(db)
    age, stale = botsync.staleness(st)
    return {
        "enabled": bool(get_settings().botsync_secret),
        "last_at": st.get("last_at"),
        "age_minutes": age,
        "stale": stale,
    }


class WaitingOut(BaseModel):
    telegram_id: int
    full_name: str
    bot: str
    until: date | None
    since: date | None


class UnmatchedOut(BaseModel):
    id: int
    full_name: str
    telegram_id: int | None


class StatusOut(BaseModel):
    enabled: bool
    last_at: str | None
    age_minutes: int | None
    stale: bool
    tables: dict[str, dict]
    errors: list[str] = []
    auto: bool
    linked: int
    waiting: list[WaitingOut]
    hidden: int
    unmatched: list[UnmatchedOut]


@router.get("/botsync/status", response_model=StatusOut)
async def sync_status(db: DB, _: Master):
    st = await botsync.state(db)
    age, stale = botsync.staleness(st)
    errors = (st.get("bridge") or {}).get("errors") or []
    return StatusOut(
        enabled=bool(get_settings().botsync_secret),
        last_at=st.get("last_at"),
        age_minutes=age,
        stale=stale,
        tables=st.get("tables", {}),
        errors=[str(e)[:300] for e in errors][:10],
        auto=await botsync.is_auto(db),
        **await botsync.link_overview(db),
    )


class SettingsIn(BaseModel):
    auto: bool


@router.put("/botsync/settings")
async def sync_settings(data: SettingsIn, db: DB, master: Master):
    await botsync.set_auto(db, data.auto)
    audit(db, master, "botsync_auto", "", None, auto=data.auto)
    changed = await botsync.apply_access(db, actor=master) if data.auto else 0
    await db.commit()
    return {"auto": data.auto, "access_changed": changed}


class ApplyIn(BaseModel):
    student_id: int | None = None  # None → every linked student


@router.post("/botsync/apply")
async def apply_dates(data: ApplyIn, db: DB, master: Master):
    """«Взять дату из бота»: set exactly the bot's date (one student or all linked)."""
    ids = [data.student_id] if data.student_id is not None else None
    changed = await botsync.apply_access(db, force=True, student_ids=ids, actor=master)
    await db.commit()
    return {"access_changed": changed}


class HideIn(BaseModel):
    telegram_id: int
    hidden: bool = True


@router.post("/botsync/hide", status_code=204)
async def hide(data: HideIn, db: DB, _: Master):
    """Remove a bot student from «Ждут приглашения» (a former student, a test account…)."""
    await botsync.set_hidden(db, data.telegram_id, data.hidden)
    await db.commit()


class TestIn(BaseModel):
    bot: str


@router.post("/botsync/test")
async def test_message(data: TestIn, db: DB, master: Master):
    """«Проверить»: the bot writes to the teacher's own chat (its *_TEACHER_CHAT_ID on the
    bots' server; the platform does not know it, so telegram_id=0 stands for it)."""
    if not messages.enabled():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if data.bot not in messages.BOTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_bot")
    m = messages.queue(db, kind="test", bot=data.bot, telegram_id=0, actor=master)
    await db.commit()
    return {"id": m.id, "status": m.status}


@router.get("/botsync/messages")
async def recent_messages(db: DB, _: Master, limit: int = 20):
    """The latest messages the bots were asked to send (status, errors)."""
    rows = await db.execute(
        select(BotMessage, User.full_name)
        .outerjoin(User, User.id == BotMessage.student_id)
        .order_by(BotMessage.id.desc())
        .limit(min(max(limit, 1), 100))
    )
    return [
        {
            "id": m.id,
            "kind": m.kind,
            "bot": m.bot,
            "student": name,
            "status": m.status,
            "error": m.error,
            "created_at": m.created_at,
            "sent_at": m.sent_at,
        }
        for m, name in rows.all()
    ]

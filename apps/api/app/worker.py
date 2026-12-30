"""Background queue inside the API process (README §8.1 `worker`).

Jobs are rows with status="queued": lesson recordings, answer reviews and AI
vocabulary rounds; plus new dictionary words waiting for their entry (state="pending").
One loop handles them one by one — enough for ~50 students on a 2 GB server.
A restart re-queues rows left in "processing".
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.automation import tick
from app.core import db as dbmod
from app.core.config import get_settings
from app.core.media import private_path
from app.models import Recording, Review, VocabSession

log = logging.getLogger("worker")
_last_cleanup = 0.0
_last_tick = 0.0
TICK = 300  # seconds between runs of the periodic jobs (app/automation.py)


async def _claim(db, model):
    row = (
        await db.execute(select(model).where(model.status == "queued").order_by(model.id).limit(1))
    ).scalar_one_or_none()
    if row is None:
        return None
    res = await db.execute(
        update(model).where(model.id == row.id, model.status == "queued").values(status="processing")
    )
    await db.commit()
    if res.rowcount != 1:
        return None
    await db.refresh(row)
    return row


async def _run(db, row, fn) -> None:
    try:
        await fn(db, row)
        row.status, row.error = "ready", ""
    except Exception as e:  # noqa: BLE001 — any failure is shown to the teacher with a retry button
        log.exception("job %s#%s failed", type(row).__name__, row.id)
        await db.rollback()
        await db.refresh(row)
        row.status, row.error = "failed", f"{type(e).__name__}: {e}"[:500]
    await db.commit()


async def process_once() -> int:
    """Handle at most one job of each kind. Returns how many were handled."""
    from app.feedback.service import process_review
    from app.recordings.notes import process as process_recording
    from app.vocab.enrich import enrich_pending
    from app.vocab.exercises import generate as generate_vocab

    done = 0
    async for db in dbmod.get_db():
        vs = await _claim(db, VocabSession)  # a student is waiting on the page: first
        if vs is not None:
            await _run(db, vs, generate_vocab)
            done += 1
        r = await _claim(db, Review)
        if r is not None:
            await _run(db, r, process_review)
            done += 1
        rec = await _claim(db, Recording)
        if rec is not None:
            await _run(db, rec, process_recording)
            done += 1
        done += await enrich_pending(db)
    return done


async def cleanup_media() -> int:
    """Delete original video files older than RECORDING_VIDEO_DAYS (audio and notes stay)."""
    days = get_settings().recording_video_days
    n = 0
    async for db in dbmod.get_db():
        rows = await db.execute(
            select(Recording).where(
                Recording.kind == "video",
                Recording.media_deleted_at.is_(None),
                Recording.media_name.is_not(None),
                Recording.created_at < datetime.now(UTC) - timedelta(days=days),
            )
        )
        for r in rows.scalars():
            if r.audio_name or r.status == "ready":  # keep the only copy until notes exist
                private_path(r.media_name).unlink(missing_ok=True)
                r.media_deleted_at = datetime.now(UTC)
                n += 1
        await db.commit()
    return n


async def requeue_stuck() -> None:
    async for db in dbmod.get_db():
        for model in (Review, Recording, VocabSession):
            await db.execute(update(model).where(model.status == "processing").values(status="queued"))
        await db.commit()


async def run_forever() -> None:
    global _last_cleanup, _last_tick
    import os
    if os.getenv("IELTS_REVIEW_WORKER") == "1":
        from app.feedback.service import process_review
        from app.models import Block
        eligible = select(Block.id).where(Block.content["approve_feedback"].as_boolean().is_(True))
        async for db in dbmod.get_db():
            await db.execute(update(Review).where(Review.status == "processing",
                             Review.block_id.in_(eligible)).values(status="queued"))
            await db.commit()
        while True:
            try:
                async for db in dbmod.get_db():
                    row = await db.scalar(select(Review).where(Review.status == "queued",
                        Review.block_id.in_(eligible)).order_by(Review.id).limit(1))
                    if row:
                        claimed = await db.execute(update(Review).where(Review.id == row.id,
                            Review.status == "queued").values(status="processing"))
                        await db.commit()
                        if claimed.rowcount:
                            await _run(db, row, process_review)
                await asyncio.sleep(2)
            except Exception:
                log.exception("IELTS review queue")
                await asyncio.sleep(10)
    try:
        await requeue_stuck()
    except Exception:  # noqa: BLE001 — e.g. a table the migration has not created yet: keep the loop alive
        log.exception("requeue_stuck")
    while True:
        try:
            if time.monotonic() - _last_cleanup > 3600:
                _last_cleanup = time.monotonic()
                await cleanup_media()
            if time.monotonic() - _last_tick > TICK:
                _last_tick = time.monotonic()
                await tick()
            if not await process_once():
                await asyncio.sleep(3)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("worker loop")
            await asyncio.sleep(10)


@contextlib.asynccontextmanager
async def lifespan(app):
    task = None
    s = get_settings()
    if s.worker_enabled and s.env != "test":
        task = asyncio.create_task(run_forever())
    yield
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

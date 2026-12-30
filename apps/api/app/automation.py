"""What the platform does by itself, and the periodic jobs behind it (25.12.2026).

`reminders` start switched off: students get nothing until the master has approved the texts and
turned them on, and they can only be turned on when the bridge on the bots' server knows them.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from app import pay, reminders
from app.audit import audit
from app.auth.deps import DB, Master
from app.botsync import messages
from app.core import db as dbmod
from app.core.clock import MSK
from app.models import AppSetting, BotMessage

log = logging.getLogger("automation")
router = APIRouter(tags=["automation"])

REPORT_HOUR = 9  # Monday, Moscow time


class SettingsPatch(BaseModel):
    reminders: bool | None = None
    practice: bool | None = None
    weekly_report: bool | None = None


@router.get("/automation")
async def get_automation(db: DB, _: Master):
    return {
        **await reminders.settings(db),
        "bridge_ready": await messages.bridge_ready(db),
        "texts": reminders.TEXTS,
    }


@router.put("/automation")
async def set_automation(data: SettingsPatch, db: DB, master: Master):
    change = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None}
    if change.get("reminders") and not await messages.bridge_ready(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "bridge_old")
    row = await db.get(AppSetting, reminders.KEY)
    if row is None:
        db.add(AppSetting(key=reminders.KEY, value=change))
    else:
        row.value = {**row.value, **change}
    audit(db, master, "automation", "", None, **change)
    await db.commit()
    return await get_automation(db, master)


# ── the weekly report in the master's Telegram ───────────────────────────


async def send_week_report(db, now: datetime | None = None) -> bool:
    """On Monday morning: last week's lessons and what is owed to whom, once, through the bot the
    master's own chat belongs to. Nothing is sent for a week without classes and debts."""
    now = (now or datetime.now(UTC)).astimezone(MSK)
    if now.weekday() != 0 or now.hour < REPORT_HOUR:
        return False
    if not (await reminders.settings(db))["weekly_report"] or not await messages.bridge_ready(db):
        return False
    week = now.date() - timedelta(days=7)
    ref = f"week_report:{week}"
    if await db.scalar(select(BotMessage.id).where(BotMessage.ref == ref)):
        return False
    r = await pay.report(db, week)
    lines = [
        {"name": t["name"], "lessons": t["held"], "owed": t["owed"]}
        for t in r["teachers"]
        if t["held"] or t["owed"]
    ]
    if not lines and not r["total"]["unmarked"]:
        return False
    messages.queue(
        db,
        kind=messages.REPORT,
        bot="ege",
        telegram_id=0,  # the bot's teacher chat: the bridge knows it, the platform does not
        url=reminders.link(f"/pay?week={week}"),
        data={
            "week": f"{r['start']:%d.%m}–{r['end']:%d.%m}",
            "lines": lines[:30],
            "unmarked": r["total"]["unmarked"],
            "no_rate": r["total"]["no_rate"],
        },
        ref=ref,
    )
    await db.commit()
    return True


# ── periodic jobs ────────────────────────────────────────────────────────


async def tick() -> None:
    """Every few minutes, from the worker. Each job stands alone: one failing stops no other."""
    from app.learn.practice import make_practice
    from app.schedule.presence import mark_held
    from app.stats.parents import prepare_last_month

    jobs = (
        mark_held,  # before the weekly report, which counts them
        reminders.queue_due,
        send_week_report,
        pay.refresh_usd,
        make_practice,
        prepare_last_month,
    )
    for job in jobs:
        async for db in dbmod.get_db():
            try:
                await job(db)
            except Exception:  # noqa: BLE001 — e.g. cbr.ru is down: try again at the next tick
                log.exception("job %s", job.__name__)
                await db.rollback()

"""Event bus and shared state for live lessons (README §7.2).

Redis pub/sub in Docker / on the server; an in-process fallback when Redis is
not configured (tests, the quick SQLite run). One API process is enough for
the MVP, so the fallback is also a valid single-server mode.

Channels:
  live:{assignment_id}:teacher  — answers, joins, page changes, submissions (for the panel)
  live:{assignment_id}:class    — control state changes and hints (for students;
                                  a message with "to" is delivered to that student only)
State:
  live:{assignment_id}:state    — {page, task, locked, reveal, timer_end, spotlight}
  live:{assignment_id}:presence — student_id -> {page, at}: who is connected and on which page
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from app.core.config import get_settings

log = logging.getLogger("live")

DEFAULT_STATE: dict[str, Any] = {
    "page": 0,
    "task": None,  # where on the page the teacher brought the class: {block_id, line}; null — its top
    "locked": False,
    "reveal": False,
    "timer_end": None,
    "spotlight": None,
    "audio": None,  # teacher-controlled listening: {block_id, playing, position, at}
}


class MemoryBus:
    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._state: dict[str, dict] = {}
        self._hashes: dict[str, dict[str, dict]] = defaultdict(dict)

    async def publish(self, channel: str, msg: dict) -> None:
        for q in list(self._subs.get(channel, ())):
            q.put_nowait(msg)

    async def subscribe(self, channel: str) -> AsyncIterator[dict]:
        q: asyncio.Queue = asyncio.Queue()
        self._subs[channel].add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self._subs[channel].discard(q)

    async def get_state(self, key: str) -> dict:
        return {**DEFAULT_STATE, **self._state.get(key, {})}

    async def set_state(self, key: str, state: dict) -> None:
        self._state[key] = state

    async def hset(self, key: str, field: str, value: dict) -> None:
        self._hashes[key][field] = value

    async def hgetall(self, key: str) -> dict[str, dict]:
        return dict(self._hashes.get(key, {}))

    async def hget(self, key: str, field: str) -> dict | None:
        return self._hashes.get(key, {}).get(field)

    async def hdel(self, key: str, field: str) -> None:
        self._hashes.get(key, {}).pop(field, None)


class RedisBus:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis

        self.r = redis.from_url(url, decode_responses=True)

    async def publish(self, channel: str, msg: dict) -> None:
        await self.r.publish(channel, json.dumps(msg, ensure_ascii=False, default=str))

    async def subscribe(self, channel: str) -> AsyncIterator[dict]:
        ps = self.r.pubsub()
        await ps.subscribe(channel)
        try:
            async for m in ps.listen():
                if m.get("type") == "message":
                    yield json.loads(m["data"])
        finally:
            await ps.unsubscribe(channel)
            await ps.aclose()

    async def get_state(self, key: str) -> dict:
        raw = await self.r.get(key)
        return {**DEFAULT_STATE, **(json.loads(raw) if raw else {})}

    async def set_state(self, key: str, state: dict) -> None:
        await self.r.set(key, json.dumps(state, default=str), ex=60 * 60 * 24 * 7)

    async def hset(self, key: str, field: str, value: dict) -> None:
        await self.r.hset(key, field, json.dumps(value, default=str))
        await self.r.expire(key, 60 * 60 * 24)

    async def hgetall(self, key: str) -> dict[str, dict]:
        return {k: json.loads(v) for k, v in (await self.r.hgetall(key)).items()}

    async def hget(self, key: str, field: str) -> dict | None:
        raw = await self.r.hget(key, field)
        return json.loads(raw) if raw else None

    async def hdel(self, key: str, field: str) -> None:
        await self.r.hdel(key, field)


_bus: MemoryBus | RedisBus | None = None


def get_bus() -> MemoryBus | RedisBus:
    global _bus
    if _bus is None:
        s = get_settings()
        if s.redis_url and s.env != "test" and s.live_bus == "redis":
            _bus = RedisBus(s.redis_url)
        else:
            _bus = MemoryBus()
    return _bus


def teacher_channel(aid: int) -> str:
    return f"live:{aid}:teacher"


def class_channel(aid: int) -> str:
    return f"live:{aid}:class"


def state_key(aid: int) -> str:
    return f"live:{aid}:state"


def presence_key(aid: int) -> str:
    return f"live:{aid}:presence"


async def safe_publish(channel: str, msg: dict) -> None:
    """Live updates must never break saving an answer."""
    try:
        await get_bus().publish(channel, msg)
    except Exception:  # noqa: BLE001
        log.exception("live publish failed")

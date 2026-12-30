"""AI calls in one place: Claude (text, JSON, images), speech-to-text, cost log.

Every call writes an AiCost row (the caller commits). Without API keys and
outside prod the module runs in demo mode: no network, canned results, so the
whole flow can be clicked through locally and tested.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.models import AiCost

log = logging.getLogger("ai")

# $ per 1M tokens (input, output); whisper-1 is per minute.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
WHISPER_PER_MIN = 0.006
# Models that accept the server-side refusal fallback ("default" routing).
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AiError(Exception):
    """A call that produced no usable result (refusal, cut off, bad JSON)."""


def _cost(model: str, inp: int, out: int) -> float:
    pin, pout = PRICES.get(model, (4.0, 20.0))
    return round((inp * pin + out * pout) / 1_000_000, 6)


def log_cost(db, kind: str, model: str, inp=0, out=0, audio_seconds=0.0, student_id=None, teacher_id=None):
    usd = _cost(model, inp, out) + (audio_seconds / 60) * WHISPER_PER_MIN if model != "demo" else 0.0
    db.add(
        AiCost(
            kind=kind,
            model=model,
            input_tokens=inp,
            output_tokens=out,
            audio_seconds=audio_seconds,
            usd=round(usd, 6),
            student_id=student_id,
            teacher_id=teacher_id,
        )
    )


_client = None


def _anthropic():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key, max_retries=3)
    return _client


async def claude(
    db,
    kind: str,
    *,
    model: str,
    system: str | list,
    content: str | list,
    schema: dict | None = None,
    max_tokens: int = 16000,
    effort: str | None = None,
    think: bool = True,
    timeout: float | None = None,
    demo: Callable[[], Any] | None = None,
    student_id: int | None = None,
    teacher_id: int | None = None,
) -> Any:
    """One Claude request. With `schema` returns the parsed JSON object, else text.

    For answers a person waits for: `think=False` answers straight away (thinking also eats into
    max_tokens), `timeout` (seconds) gives up on a slow try, repeats it once and then raises AiError."""
    s = get_settings()
    if s.ai_demo:
        log_cost(db, kind, "demo", student_id=student_id, teacher_id=teacher_id)
        return demo() if demo else ("{}" if schema is None else {})
    if not s.anthropic_api_key:
        raise AiError("no_api_key")

    params: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": content}],
    }
    output_config: dict[str, Any] = {}
    if schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    if effort:
        output_config["effort"] = effort
    if output_config:
        params["output_config"] = output_config
    if not think:
        params["thinking"] = {"type": "disabled"}

    client = _anthropic()
    if timeout:
        client = client.with_options(timeout=timeout, max_retries=1)
    # Long gradings think a lot: stream so large max_tokens never hits HTTP timeouts.
    if model in _FALLBACK_MODELS:
        stream = client.beta.messages.stream(**params, betas=[_FALLBACK_BETA], fallbacks="default")
    else:
        stream = client.messages.stream(**params)
    try:
        async with stream as st:
            msg = await st.get_final_message()
    except Exception as e:
        if not timeout:
            raise
        log.warning("%s: %s: %s", kind, type(e).__name__, str(e)[:200])
        raise AiError("unavailable") from e

    u = msg.usage
    inp = (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) // 10
    log_cost(
        db, kind, msg.model or model, inp, u.output_tokens or 0, student_id=student_id, teacher_id=teacher_id
    )

    if msg.stop_reason == "refusal":
        raise AiError("refusal")
    text = "".join(b.text for b in msg.content if b.type == "text")
    if msg.stop_reason == "max_tokens":
        raise AiError("cut_off")
    if schema is None:
        return text
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise AiError("bad_json") from e


# ── audio ────────────────────────────────────────────────────────────────


async def _run(*args: str) -> str:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise AiError(f"{args[0]} failed: {err.decode(errors='ignore')[-300:]}")
    return out.decode(errors="ignore")


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


async def duration_of(path: Path) -> float | None:
    if not has_ffmpeg():
        return None
    out = await _run(
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)
    )
    try:
        return float(out.strip())
    except ValueError:
        return None


async def to_speech_audio(src: Path, dst: Path) -> None:
    """Mono 16 kHz 32 kbit/s mp3: enough for speech, ~14 MB per hour."""
    await _run(
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "32k",
        str(dst),
    )


async def _split(src: Path, seconds: int) -> list[Path]:
    pattern = src.with_name(src.stem + "_part%03d.mp3")
    await _run(
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        "-f",
        "segment",
        "-segment_time",
        str(seconds),
        "-c",
        "copy",
        str(pattern),
    )
    return sorted(src.parent.glob(src.stem + "_part*.mp3"))


async def transcribe(
    db, path: Path, kind: str, student_id=None, teacher_id=None, language: str | None = None
):
    """Speech → [{start, end, text}] with timestamps; whisper-1 like the bots.

    Files over the 25 MB API limit are cut into 20-minute parts.
    """
    s = get_settings()
    import os

    if os.getenv("IELTS_REVIEW_WORKER") == "1" and kind == "speaking_stt":
        python = Path(os.environ["LOCALAPPDATA"]) / "Python/pythoncore-3.14-64/python.exe"
        script = (
            "import sys;from faster_whisper import WhisperModel;"
            "m=WhisperModel('medium',device='cpu',compute_type='int8',local_files_only=True);"
            "parts,_=m.transcribe(sys.argv[1],language='en',vad_filter=True);"
            "print(' '.join(s.text for s in parts))"
        )
        process = await asyncio.create_subprocess_exec(
            str(python),
            "-X",
            "utf8",
            "-c",
            script,
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items() if not k.endswith("API_KEY")},
        )
        out, _ = await process.communicate()
        if process.returncode or not out.strip():
            raise AiError("Local transcription failed or no speech detected")
        return [{"start": 0, "end": 0, "text": out.decode("utf8").strip()}]
    if not s.openai_api_key:
        if s.ai_demo:
            log_cost(db, kind, "demo", student_id=student_id, teacher_id=teacher_id)
            return [
                {"start": 0.0, "end": 5.0, "text": "(демо-режим: ключ OpenAI не задан, расшифровки нет)"},
                {"start": 5.0, "end": 12.0, "text": "Teacher: Today we are talking about the weather."},
                {"start": 12.0, "end": 18.0, "text": "Student: Yesterday it rain all day."},
            ]
        raise AiError("no_openai_key")

    import httpx

    parts = [path] if path.stat().st_size < 24 * 1024 * 1024 else await _split(path, 1200)
    segments: list[dict] = []
    offset = 0.0
    total = 0.0
    async with httpx.AsyncClient(timeout=600) as http:
        for part in parts:
            data = {"model": "whisper-1", "response_format": "verbose_json"}
            if language:
                data["language"] = language
            with part.open("rb") as f:
                r = await http.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {s.openai_api_key}"},
                    data=data,
                    files={"file": (part.name, f, "audio/mpeg")},
                )
            if r.status_code != 200:
                raise AiError(f"stt_{r.status_code}")
            body = r.json()
            for seg in body.get("segments") or [
                {"start": 0, "end": body.get("duration", 0), "text": body["text"]}
            ]:
                segments.append(
                    {
                        "start": round(seg["start"] + offset, 1),
                        "end": round(seg["end"] + offset, 1),
                        "text": seg["text"].strip(),
                    }
                )
            dur = float(body.get("duration") or 0)
            offset += dur
            total += dur
            if part != path:
                part.unlink(missing_ok=True)
    log_cost(db, kind, "whisper-1", audio_seconds=total, student_id=student_id, teacher_id=teacher_id)
    return segments


def transcript_text(segments: list[dict], with_time: bool = True) -> str:
    def ts(x: float) -> str:
        return f"{int(x // 60):02d}:{int(x % 60):02d}"

    return "\n".join(f"[{ts(s['start'])}] {s['text']}" if with_time else s["text"] for s in segments)

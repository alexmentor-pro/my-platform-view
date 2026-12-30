"""Lesson notes from a recording (README §9.4).

recording file → speech audio (ffmpeg) → transcript with timestamps (whisper-1)
→ Claude: who said what (by context) + notes by the template below.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.ai import claude, duration_of, has_ffmpeg, to_speech_audio, transcribe, transcript_text
from app.core.config import get_settings
from app.core.media import private_root
from app.feedback.address import form
from app.models import Group, GroupMember, Recording, StudentProfile, User

SYSTEM = """Ты — методист, который делает конспекты уроков английского языка (подготовка к ЕГЭ и IELTS) по расшифровке записи.

Расшифровка сделана автоматически с общей записи: голоса не разделены, в тексте возможны ошибки распознавания. Кто говорит, определяй по контексту: учитель объясняет, задаёт вопросы, исправляет; ученики отвечают. В группе опирайся на обращения по имени и на то, кому адресован вопрос. Если не уверен, кто из учеников сделал ошибку, ставь student_id = 0 и имя «не определён», не приписывай ошибку наугад.

Пиши по-русски, примеры на английском. Конспект читают ученики (14–17 лет) и учитель, поэтому коротко, конкретно, без воды.

Правила:
- Только то, что реально было на уроке. Ничего не выдумывай; если раздела на уроке не было, оставь пустой список или пустую строку.
- Лексика и грамматика — с примерами из урока.
- Ошибки ученика: что сказал → как правильно → коротко почему. Не включай оговорки, которые ученик сам сразу исправил, и ошибки распознавания речи.
- Домашнее задание — только если его назвали на уроке, дословно по смыслу.
- Блок teacher видит только учитель: на чём застряли, кого стоит подтянуть, идеи на следующий урок."""

_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


SCHEMA = _obj(
    {
        "topic": _STR,
        "summary": _STR,
        "covered": _STRS,
        "vocabulary": {"type": "array", "items": _obj({"item": _STR, "meaning": _STR, "example": _STR})},
        "grammar": {"type": "array", "items": _obj({"point": _STR, "example": _STR})},
        "homework": _STR,
        "review_next": _STRS,
        "students": {
            "type": "array",
            "items": _obj(
                {
                    "student_id": {"type": "integer"},
                    "name": _STR,
                    "did_well": _STR,
                    "mistakes": {"type": "array", "items": _obj({"said": _STR, "better": _STR, "why": _STR})},
                }
            ),
        },
        "teacher": _obj({"stuck_on": _STRS, "needs_support": _STRS, "next_lesson_ideas": _STRS}),
    }
)


def _demo(roster: list[tuple[int, str]]) -> dict:
    sid, name = roster[0] if roster else (0, "не определён")
    return {
        "topic": "Weather forecast (демо-конспект)",
        "summary": "Демо-режим: ключи AI не заданы, поэтому это пример, а не настоящий конспект урока.",
        "covered": ["Лексика по теме «Погода»", "Past Simple в рассказе о вчерашнем дне"],
        "vocabulary": [
            {"item": "heatwave", "meaning": "сильная жара", "example": "There was a heatwave last July."}
        ],
        "grammar": [{"point": "Past Simple: правильные глаголы", "example": "It rained all day."}],
        "homework": "Homework 1, упражнения 1–3",
        "review_next": ["Окончание -ed в Past Simple"],
        "students": [
            {
                "student_id": sid,
                "name": name,
                "did_well": "Активно отвечал(а), хорошо использовал(а) новую лексику.",
                "mistakes": [
                    {
                        "said": "Yesterday it rain all day.",
                        "better": "Yesterday it rained all day.",
                        "why": "Прошедшее время: правильный глагол получает -ed.",
                    }
                ],
            }
        ],
        "teacher": {
            "stuck_on": ["Past Simple"],
            "needs_support": [name],
            "next_lesson_ideas": ["Мини-квиз на -ed"],
        },
    }


async def roster(db, rec: Recording) -> list[tuple[int, str]]:
    if rec.student_id:
        u = await db.get(User, rec.student_id)
        return [(u.id, u.full_name)] if u else []
    rows = await db.execute(
        select(User.id, User.full_name)
        .join(GroupMember, GroupMember.student_id == User.id)
        .where(GroupMember.group_id == rec.group_id)
        .order_by(User.full_name)
    )
    return [(i, n) for i, n in rows]


async def names_list(db, people: list[tuple[int, str]]) -> str:
    """The students of the class for the prompt, each with the gender the notes should use."""
    rows = await db.execute(
        select(StudentProfile.user_id, StudentProfile.gender).where(
            StudentProfile.user_id.in_([i for i, _ in people])
        )
    )
    genders = {i: g for i, g in rows}
    return "\n".join(f"- student_id={i}: {n} ({form(genders.get(i))})" for i, n in people) or "- (список пуст)"


async def process(db, rec: Recording) -> None:
    """Runs in the worker. Raises on failure; the worker records the error."""
    src = private_root() / rec.media_name if rec.media_name else None
    audio = private_root() / rec.audio_name if rec.audio_name else None
    if audio is None or not audio.exists():
        if src is None or not src.exists():
            raise RuntimeError("file_missing")
        if has_ffmpeg():
            audio = src.with_name(Path(rec.media_name).stem + "_speech.mp3")
            await to_speech_audio(src, audio)
            rec.audio_name = audio.name
        else:
            audio = src
        rec.duration = await duration_of(audio)
        await db.commit()

    if not rec.transcript:
        rec.transcript = await transcribe(db, audio, "lesson_transcript", teacher_id=rec.teacher_id)
        await db.commit()

    people = await roster(db, rec)
    teacher = await db.get(User, rec.teacher_id)
    who = (
        f"Индивидуальное занятие. Учитель: {teacher.full_name if teacher else '?'}. "
        if rec.student_id
        else f"Групповое занятие ({(await db.get(Group, rec.group_id)).name}). "
        f"Учитель: {teacher.full_name if teacher else '?'}. "
    )
    names = await names_list(db, people)
    content = (
        f"{who}\nУченики:\n{names}\n\nТема по расписанию: {rec.title or 'не указана'}\n\n"
        f"Расшифровка с метками времени:\n{transcript_text(rec.transcript)}"
    )
    s = get_settings()
    rec.notes = await claude(
        db,
        "lesson_notes",
        model=s.ai_model_main,
        system=SYSTEM,
        content=content,
        schema=SCHEMA,
        max_tokens=32000,
        effort="medium",
        demo=lambda: _demo(people),
        teacher_id=rec.teacher_id,
    )


def for_student(notes: dict, student_id: int) -> dict:
    """What a student sees: shared part + only their own mistakes; no teacher block."""
    out = {k: v for k, v in (notes or {}).items() if k not in ("teacher", "students")}
    out["mine"] = next((x for x in notes.get("students", []) if x.get("student_id") == student_id), None)
    return out

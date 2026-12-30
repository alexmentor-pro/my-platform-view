"""Legal documents and consents to personal data processing (README 10.3).

The documents are stored as editions in `legal_docs` and published by the master on the site.
Each consent records the edition of its document that was accepted. A consent stays valid
until an edition published with `reconsent` (the master's choice) — then everyone is asked again.
"""

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from app.models import Consent, LegalDoc

DOCS: dict[str, str] = {
    "offer": "Договор-оферта",
    "privacy": "Политика обработки персональных данных",
    "consent": "Согласие на обработку персональных данных",
    "parent-consent": "Согласие законного представителя",
}
# consent kind → the document it is given to
CONSENT_DOCS: dict[str, str] = {"student": "consent", "parent": "parent-consent"}

MSK = timezone(timedelta(hours=3))  # editions are dated in Moscow time (no DST since 2014)
FIRST_EDITION_DIR = Path(__file__).parent / "first_edition"
FIRST_VERSION = "2026-12-04"


def normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def first_edition() -> dict[str, str]:
    """Texts of edition 2026-12-04 (seeded by migration 0006; tests seed them the same way)."""
    return {doc: normalize((FIRST_EDITION_DIR / f"{doc}.md").read_text(encoding="utf-8")) for doc in DOCS}


async def current_edition(db, doc: str) -> LegalDoc | None:
    return await db.scalar(select(LegalDoc).where(LegalDoc.doc == doc).order_by(LegalDoc.id.desc()).limit(1))


async def next_version(db, doc: str, now: datetime | None = None) -> str:
    """Today's date in Moscow; a second edition the same day gets ".2", and so on."""
    day = (now or datetime.now(UTC)).astimezone(MSK).date().isoformat()
    same_day = select(LegalDoc.version).where(LegalDoc.doc == doc, LegalDoc.version.like(f"{day}%"))
    taken = set(await db.scalars(same_day))
    if day not in taken:
        return day
    n = 2
    while f"{day}.{n}" in taken:
        n += 1
    return f"{day}.{n}"


async def consent_editions(db, kind: str) -> tuple[str | None, set[str]]:
    """(the edition a consent of this kind must be given to now, editions whose consents count).

    Consents to the latest edition published with `reconsent`, or to any later one, are valid."""
    rows = (
        await db.execute(
            select(LegalDoc.version, LegalDoc.reconsent)
            .where(LegalDoc.doc == CONSENT_DOCS[kind])
            .order_by(LegalDoc.id)
        )
    ).all()
    if not rows:
        return None, set()
    start = max((i for i, r in enumerate(rows) if r.reconsent), default=0)
    return rows[-1].version, {r.version for r in rows[start:]}


async def has_consent(db, student_id: int, kind: str = "student") -> bool:
    _, valid = await consent_editions(db, kind)
    if not valid:
        return False
    row = await db.execute(
        select(Consent.id)
        .where(Consent.student_id == student_id, Consent.kind == kind, Consent.version.in_(valid))
        .limit(1)
    )
    return row.first() is not None

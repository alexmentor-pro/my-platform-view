"""The platform's clock: Moscow time (UTC+3, no DST since 2014), whatever the server or the
browser says (owner's decision 08.12.2026). Days — access terms, stats calendars, AI costs
by day — are Moscow days; the web app shows and takes times in Moscow time too."""

from datetime import UTC, date, datetime, timedelta, timezone

MSK = timezone(timedelta(hours=3))


def msk_today() -> date:
    return datetime.now(UTC).astimezone(MSK).date()


def msk_day(dt: datetime) -> date:
    """The Moscow date of a moment (naive datetimes are UTC, as stored)."""
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(MSK).date()

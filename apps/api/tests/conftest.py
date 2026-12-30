import os
import tempfile
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

# Default: throwaway SQLite file. Set TEST_DATABASE_URL to run the same
# tests on PostgreSQL (the database is wiped: tables dropped and recreated).
_DB_FILE = Path(tempfile.gettempdir()) / f"platform_test_{os.getpid()}.db"
os.environ["DATABASE_URL"] = (
    os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_DB_FILE.as_posix()}"
)
os.environ["ENV"] = "test"
os.environ["MEDIA_DIR"] = str(Path(tempfile.gettempdir()) / f"platform_test_media_{os.getpid()}")
os.environ["ANTHROPIC_API_KEY"] = ""  # AI runs in demo mode in tests: no network calls
os.environ["OPENAI_API_KEY"] = ""
os.environ["SMTP_HOST"] = os.environ["POSTBOX_KEY_ID"] = ""  # no real letters, whatever .env says

from app.core import db as dbmod  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.legal import CONSENT_DOCS, FIRST_VERSION, first_edition  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, Exam, LegalDoc, Role, User  # noqa: E402

PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session", autouse=True)
async def database():
    _DB_FILE.unlink(missing_ok=True)
    engine = dbmod.init_engine(os.environ["DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async for db in dbmod.get_db():
        db.add_all([Exam(code="ege", name="ЕГЭ", config={}), Exam(code="ielts", name="IELTS", config={})])
        # the first edition of the legal documents, as migration 0006 seeds it
        db.add_all(
            LegalDoc(doc=doc, version=FIRST_VERSION, text=text, reconsent=doc in CONSENT_DOCS.values())
            for doc, text in first_edition().items()
        )
        for email, name, role in [
            ("master@example.com", "Master", Role.master),
            ("teacher.a@example.com", "Teacher A", Role.teacher),
            ("teacher.b@example.com", "Teacher B", Role.teacher),
        ]:
            u = User(email=email, full_name=name, role=role, password_hash=hash_password(PASSWORD))
            u.can_author = True  # the tests' teachers make courses; hired ones: test_hired_teachers.py
            db.add(u)
        await db.commit()
    yield
    await engine.dispose()
    _DB_FILE.unlink(missing_ok=True)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def login(c: AsyncClient, email: str) -> AsyncClient:
    r = await c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
async def anon():
    async with _client() as c:
        yield c


@pytest.fixture
async def master():
    async with _client() as c:
        yield await login(c, "master@example.com")


@pytest.fixture
async def teacher_a():
    async with _client() as c:
        yield await login(c, "teacher.a@example.com")


@pytest.fixture
async def teacher_b():
    async with _client() as c:
        yield await login(c, "teacher.b@example.com")

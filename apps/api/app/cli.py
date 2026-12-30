"""Admin commands.

python -m app.cli seed-dev   (local only: test master, teachers, students)

python -m app.cli create-master --email you@example.com --name "Имя"
    (the password is asked interactively, never passed on the command line)
python -m app.cli seed-exams

python -m app.cli export-course --id 3 --out ege.tar        (--out - writes to stdout)
python -m app.cli import-course ege.tar --owner you@example.com [--title "…"]   (- reads stdin)
    Move a course with its media between databases (app/content/transfer.py).

python -m app.cli protect-media [--remove] NAME... | --list
    Lesson files open to students only through an assignment (app/content/protected.py).

python -m app.cli login-link --email someone@example.com [--minutes 10]
    One-time sign-in link for an active user (test accounts, a locked-out teacher).
    Prints the link; it works once and only for the given minutes.

python -m app.cli reading-layout [--apply]
    Reading pages: the text on the left, the tasks on the right (app/content/layout.py).
    Without --apply only shows what would change.
"""

import argparse
import asyncio
import getpass
import sys
from pathlib import Path

from sqlalchemy import select

from app.core.db import get_db
from app.core.security import hash_password
from app.models import Exam, Role, User

EXAMS = [("ege", "ЕГЭ по английскому"), ("ielts", "IELTS")]


async def _create_master(email: str, name: str, password: str) -> None:
    async for db in get_db():
        exists = (await db.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
        if exists:
            print(f"User {email} already exists (role={exists.role}).")
            return
        db.add(
            User(email=email.lower(), full_name=name, role=Role.master, password_hash=hash_password(password))
        )
        await db.commit()
        print(f"Master {email} created.")


async def _seed_exams() -> None:
    async for db in get_db():
        for code, name in EXAMS:
            if await db.get(Exam, code) is None:
                db.add(Exam(code=code, name=name, config={}))
        await db.commit()
        print("Exams:", ", ".join(c for c, _ in EXAMS))


async def _seed_vocab() -> None:
    from app.vocab.library import seed

    async for db in get_db():
        n = await seed(db)
        print(f"Vocabulary library: {n} new lists")


async def _seed_dev() -> None:
    """Local development only: master + two teachers + a few students.

    Password: DEV_SEED_PASSWORD from the environment, else change-me-local-only.
    """
    import os

    from app.models import StudentProfile, StudentTeacherHistory

    pw = os.environ.get("DEV_SEED_PASSWORD") or "change-me-local-only"
    await _seed_exams()
    async for db in get_db():
        if (await db.execute(select(User).where(User.email == "master@example.com"))).scalar_one_or_none():
            print("Dev data already present.")
            return
        h = hash_password(pw)

        def staff(email: str, name: str, role: Role, h: str = h) -> User:
            return User(email=email, full_name=name, role=role, password_hash=h)

        master = staff("master@example.com", "Мастер (dev)", Role.master)
        ta = staff("teacher.a@example.com", "Учитель А (dev)", Role.teacher)
        tb = staff("teacher.b@example.com", "Учитель Б (dev)", Role.teacher)
        db.add_all([master, ta, tb])
        await db.flush()
        for name, exam, teacher in [
            ("Анна Петрова", "ege", master),
            ("Иван Смирнов", "ege", master),
            ("Мария Ким", "ielts", ta),
            ("Олег Орлов", "ege", tb),
        ]:
            s = User(full_name=name, role=Role.student)
            db.add(s)
            await db.flush()
            db.add(StudentProfile(user_id=s.id, teacher_id=teacher.id, exam_code=exam))
            db.add(StudentTeacherHistory(student_id=s.id, teacher_id=teacher.id))
        await db.commit()
        print("Dev users: master@, teacher.a@, teacher.b@example.com; password = DEV_SEED_PASSWORD")


async def _export_course(course_id: int, out: str) -> dict:
    from app.content.transfer import export_course

    async for db in get_db():
        if out == "-":
            return await export_course(db, course_id, sys.stdout.buffer)
        with open(out, "wb") as f:
            return await export_course(db, course_id, f)
    raise RuntimeError("no database session")


async def _import_course(src: str, owner: str, title: str | None) -> dict:
    from app.content.transfer import import_course

    async for db in get_db():
        if src == "-":
            return await import_course(db, sys.stdin.buffer, owner, title)
        with open(src, "rb") as f:
            return await import_course(db, f, owner, title)
    raise RuntimeError("no database session")


async def _reading_layout(apply: bool) -> int:
    from app.content.layout import fix_reading_pages

    async for db in get_db():
        rows = await fix_reading_pages(db, apply)
        for r in rows:
            if r["status"] == "missing":
                print(f"missing  {r['course']}: no text starting «{r['passage']}»")
            else:
                verb = ("changed" if apply else "would change") if r["status"] == "changed" else "ok"
                print(
                    f"{verb:12} page {r['page_id']}  {r['course']} / {r['where']}"
                    f"  ({r['before']} → reading: text left, {r['right']} block(s) right)"
                )
        n = sum(1 for r in rows if r["status"] == "changed")
        if apply:
            print(f"{n} page(s) changed.")
        else:
            print(f"{n} page(s) to change." + (" Run with --apply to write them." if n else ""))
        return 1 if any(r["status"] == "missing" for r in rows) else 0
    raise RuntimeError("no database session")


async def _protect_media(names: list[str], remove: bool) -> list[str]:
    from app.content.protected import protected_names, set_protected
    from app.core.media import NAME_RE

    bad = [n for n in names if not NAME_RE.match(n)]
    if bad:
        raise SystemExit(f"not a media name: {', '.join(bad)}")
    async for db in get_db():
        if names:
            await set_protected(db, names, on=not remove)
        return sorted(await protected_names(db))
    raise RuntimeError("no database session")


async def _login_link(email: str, minutes: int) -> str:
    from datetime import UTC, datetime, timedelta

    from app.core.config import get_settings
    from app.core.security import new_token, token_hash
    from app.models import LoginToken

    async for db in get_db():
        u = (await db.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
        if u is None or not u.is_active:
            raise SystemExit(f"no active user {email}")
        raw = new_token()
        db.add(
            LoginToken(
                token_hash=token_hash(raw),
                user_id=u.id,
                kind="email",
                expires_at=datetime.now(UTC) + timedelta(minutes=minutes),
            )
        )
        await db.commit()
        return f"{get_settings().public_url}/login/link/{raw}"
    raise RuntimeError("no database session")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("create-master")
    m.add_argument("--email", required=True)
    m.add_argument("--name", required=True)
    sub.add_parser("seed-exams")
    sub.add_parser("seed-vocab")
    sub.add_parser("seed-dev")
    sub.add_parser("seed-demo")
    mat = sub.add_parser("import-materials")
    mat.add_argument("folder", type=Path)
    mat.add_argument("--manifest", type=Path, help="defaults to FOLDER/materials.json")
    ex = sub.add_parser("export-course")
    ex.add_argument("--id", type=int, required=True)
    ex.add_argument("--out", required=True, help="archive path, or - for stdout")
    im = sub.add_parser("import-course")
    im.add_argument("archive", help="archive path, or - for stdin")
    im.add_argument("--owner", required=True, help="e-mail of the master or teacher who will own it")
    im.add_argument("--title", help="course title (default: as exported)")
    pm = sub.add_parser("protect-media")
    pm.add_argument("names", nargs="*", help="media names (<hash>.<ext>)")
    pm.add_argument("--remove", action="store_true", help="open these files again")
    pm.add_argument("--list", action="store_true", help="only print the protected names")
    ll = sub.add_parser("login-link")
    ll.add_argument("--email", required=True)
    ll.add_argument("--minutes", type=int, default=10)
    rl = sub.add_parser("reading-layout")
    rl.add_argument("--apply", action="store_true", help="write the changes (default: only show them)")
    args = ap.parse_args(argv)

    if args.cmd == "create-master":
        pw = getpass.getpass("Password (min 10 chars): ")
        if len(pw) < 10 or pw != getpass.getpass("Repeat: "):
            print("Passwords too short or do not match.", file=sys.stderr)
            return 1
        asyncio.run(_create_master(args.email, args.name, pw))
    elif args.cmd == "seed-exams":
        asyncio.run(_seed_exams())
    elif args.cmd == "seed-vocab":
        asyncio.run(_seed_vocab())
    elif args.cmd == "seed-dev":
        from app.core.config import get_settings

        if get_settings().is_prod:
            print("seed-dev is disabled in prod.", file=sys.stderr)
            return 1
        asyncio.run(_seed_dev())
    elif args.cmd == "seed-demo":
        from app.core.config import get_settings
        from app.demo import seed_demo

        if get_settings().is_prod:
            print("seed-demo is disabled in prod.", file=sys.stderr)
            return 1

        async def fill():  # one event loop: PostgreSQL connections belong to the loop that opened them
            await _seed_dev()
            await seed_demo()
            await _seed_vocab()

        asyncio.run(fill())
    elif args.cmd == "protect-media":
        names = asyncio.run(_protect_media([] if args.list else args.names, args.remove))
        print("\n".join(names) if names else "(no protected files)")
    elif args.cmd == "login-link":
        print(asyncio.run(_login_link(args.email, max(1, min(args.minutes, 60)))))
    elif args.cmd == "reading-layout":
        return asyncio.run(_reading_layout(args.apply))
    elif args.cmd == "import-materials":
        from zipfile import BadZipFile

        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm.exc import StaleDataError

        from app.materials.transfer import import_materials

        async def run_import():
            manifest = args.manifest or args.folder / "materials.json"
            async for db in get_db():
                return await import_materials(db, args.folder, manifest)
            raise RuntimeError("no database session")

        try:
            created, updated = asyncio.run(run_import())
        except (OSError, ValueError, BadZipFile, IntegrityError, StaleDataError) as e:
            print(f"import-materials: {e}", file=sys.stderr)
            return 1
        print(f"materials: {created} created, {updated} updated")
    elif args.cmd in ("export-course", "import-course"):
        from app.content.transfer import TransferError

        try:
            if args.cmd == "export-course":
                r = asyncio.run(_export_course(args.id, args.out))
            else:
                r = asyncio.run(_import_course(args.archive, args.owner, args.title))
        except TransferError as e:
            print(f"{args.cmd}: {e}", file=sys.stderr)
            return 1
        # stdout may carry the archive itself: the summary always goes to stderr.
        print(f"{args.cmd}: {r}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

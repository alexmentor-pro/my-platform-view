"""A small course to look around in (this viewing copy only): python -m app.cli seed-demo"""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.content.blocks import validate_block
from app.core.db import get_db
from app.legal import FIRST_VERSION
from app.models import (
    Assignment,
    AssignmentMode,
    Block,
    Consent,
    Course,
    Entitlement,
    Group,
    GroupMember,
    Lesson,
    LessonSlot,
    Page,
    StudentProfile,
    Unit,
    User,
)

TITLE = "Демо-курс"
TEXT = """## A weekend without a phone

Last month Emma left her phone at home and went to a small village for two days. At first she felt \
nervous: she could not check the map or take photos. She got lost twice and had to ask people for help.

By the second day everything had changed. She talked to the owner of the café, learned how to bake bread \
and read a whole book by the river. “I thought I would miss my messages,” she says, “but I missed them \
only on the way there.”

Now Emma turns her phone off every Sunday. Her friends laugh at her, but two of them have already \
decided to try it too."""

LESSON = [
    (
        "Reading",
        [
            ("text", {"text": TEXT}, {}),
            (
                "choice",
                {
                    "instruction": "Choose the correct option.",
                    "items": [
                        {
                            "id": "1",
                            "prompt": "How did Emma feel at the beginning of the trip?",
                            "options": ["Relaxed.", "Worried.", "Bored."],
                        },
                        {
                            "id": "2",
                            "prompt": "What does Emma do now?",
                            "options": [
                                "She never uses a phone.",
                                "She goes to the village every week.",
                                "She has one day a week without a phone.",
                            ],
                        },
                    ],
                },
                {
                    "items": {"1": [1], "2": [2]},
                    "explanations": {
                        "1": "“At first she felt nervous.” Nervous = worried.",
                        "2": "“Now Emma turns her phone off every Sunday.” Every Sunday = once a week.",
                    },
                },
            ),
            (
                "choice",
                {
                    "instruction": "True, False or Not stated?",
                    "variant": "tfng",
                    "items": [
                        {"id": q, "prompt": p, "options": ["True", "False", "Not stated"]}
                        for q, p in [
                            ("1", "Emma asked local people for help."),
                            ("2", "Emma took a lot of photos in the village."),
                            ("3", "The café owner has lived in the village all his life."),
                        ]
                    ],
                },
                {
                    "items": {"1": [0], "2": [1], "3": [2]},
                    "explanations": {
                        "1": "True. She “had to ask people for help”.",
                        "2": "False. She could not take photos without her phone.",
                        "3": "Not stated. We know only that Emma talked to the owner.",
                    },
                },
            ),
        ],
    ),
    (
        "Grammar and vocabulary",
        [
            (
                "gap_fill",
                {
                    "instruction": "Put the verbs into the correct form.",
                    "text": "Last year we [[1]] to Italy. We [[2]] in a small hotel near the sea.\n"
                    "I [[3]] never [[4]] abroad before that trip.",
                    "bases": {"1": "GO", "2": "STAY", "3": "HAVE", "4": "BE"},
                },
                {"gaps": {"1": ["went"], "2": ["stayed"], "3": ["had"], "4": ["been"]}},
            ),
            (
                "matching",
                {
                    "instruction": "Match the words with their meanings.",
                    "left": [
                        {"id": "l1", "text": "journey"},
                        {"id": "l2", "text": "luggage"},
                        {"id": "l3", "text": "crowded"},
                    ],
                    "right": [
                        {"id": "r1", "text": "full of people"},
                        {"id": "r2", "text": "going from one place to another"},
                        {"id": "r3", "text": "the bags you take when you travel"},
                    ],
                },
                {"pairs": {"l1": "r2", "l2": "r3", "l3": "r1"}},
            ),
            (
                "cards",
                {
                    "instruction": "Flip the cards.",
                    "cards": [
                        {"id": "c1", "front": "delay", "back": "задержка", "example": "a two-hour delay"},
                        {"id": "c2", "front": "explore", "back": "исследовать", "example": "explore a city"},
                    ],
                },
                {},
            ),
        ],
    ),
    (
        "Writing",
        [
            (
                "writing",
                {
                    "instruction": "Write 60–80 words.",
                    "prompt": "Describe a trip you remember well. Where did you go? What went wrong?",
                    "min_words": 60,
                    "max_words": 80,
                },
                {},
            )
        ],
    ),
]


async def seed_demo() -> None:
    async for db in get_db():
        if await db.scalar(select(Course.id).where(Course.title == TITLE)):
            print("Demo course already present.")
            return
        master = await db.scalar(select(User).where(User.email == "master@example.com"))
        student = await db.scalar(
            select(User)
            .join(StudentProfile, StudentProfile.user_id == User.id)
            .where(StudentProfile.teacher_id == master.id)
            .order_by(User.id)
            .limit(1)
        )
        # sign in as a student with a password, past the consent page
        student.email, student.password_hash = "student@example.com", master.password_hash
        db.add(Consent(student_id=student.id, kind="student", version=FIRST_VERSION, given_by="demo"))
        until = date.today() + timedelta(days=3650)
        db.add(Entitlement(user_id=student.id, product="ege", valid_until=until))

        course = Course(owner_id=master.id, exam_code="ege", title=TITLE, in_library=True)
        db.add(course)
        await db.flush()
        unit = Unit(course_id=course.id, title="Unit 1. Travel")
        db.add(unit)
        await db.flush()
        lesson = Lesson(unit_id=unit.id, title="Lesson 1. A weekend trip")
        db.add(lesson)
        await db.flush()
        for p, (title, blocks) in enumerate(LESSON):
            page = Page(lesson_id=lesson.id, position=p, title=title)
            db.add(page)
            await db.flush()
            for n, (kind, content, key) in enumerate(blocks):
                validate_block(kind, content, key)
                db.add(Block(page_id=page.id, position=n, type=kind, content=content, answer_key=key))

        group = Group(teacher_id=master.id, name="Демо-группа", exam_code="ege")
        db.add(group)
        await db.flush()
        db.add(GroupMember(group_id=group.id, student_id=student.id))
        now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        db.add(
            Assignment(
                lesson_id=lesson.id, assigned_by=master.id, mode=AssignmentMode.homework,
                student_id=student.id, due_at=now + timedelta(days=7),
            )
        )
        db.add(
            LessonSlot(
                teacher_id=master.id, group_id=group.id, starts_at=now + timedelta(days=1),
                minutes=60, title="Демо-урок", lesson_id=lesson.id,
            )
        )
        await db.commit()
        print("Demo course added. Sign in: master@example.com or student@example.com")

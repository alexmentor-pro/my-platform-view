"""Russian feedback in the student's grammatical gender («ты сделала» / «ты сделал»), README 5.53.

The teacher sets it in the student's card. It is never guessed from the name: while it is empty,
the feedback is written so that the gender does not show. The line goes into the request, not into
the calibrated prompts, and says that it has nothing to do with the marks.
"""

from app.models import StudentProfile

_FORMS = {
    "f": "ученица, девушка. Обращайся к ней и пиши о ней только в женском роде: «ты сделала», «ты написала», "
    "«ты была права», «сама»",
    "m": "ученик, юноша. Обращайся к нему и пиши о нём в мужском роде: «ты сделал», «ты написал», «сам»",
}
_NEUTRAL = (
    "род не указан. Пиши по-русски так, чтобы он не был виден: «у тебя получилось», «в работе есть», "
    "без «сделал», «сделала» и «сделал(а)»"
)


def form(gender: str | None) -> str:
    return _FORMS.get(gender or "", _NEUTRAL)


async def address_line(db, student_id: int | None) -> str:
    """The line to add to the request; "" when there is no student (checks of the prompts themselves)."""
    p = await db.get(StudentProfile, student_id) if db is not None and student_id else None
    if p is None:
        return ""
    return f"\n\nКак обращаться (на баллы и оценку не влияет): {form(p.gender)}."

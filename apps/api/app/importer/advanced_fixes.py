# ruff: noqa: E501  (data table: long quoted sentences read better unwrapped)
"""Proofreading fixes for the EGE Advanced unit packs (vычитка 10.12.2026).

The DOCX files stay as the owner wrote them; every correction is applied during import so a
re-import gives the same course. Each fix must still find its text: if a DOCX is edited and a
fix no longer matches, the import stops with an error instead of silently skipping it.

Page codes: "2", "3" (reading), "4A"/"4B" (grammar), "5A"/"5B" (word formation),
"6A"/"6B" (vocabulary choice), "38" (collaborative writing), "pair" (speaking pairwork).
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Fix:
    unit: int
    page: str
    old: str
    new: str
    note: str
    regex: bool = False
    block: str = ""  # only text blocks starting with this


# ── wording, fragments, instructions, teacher keys ───────────────────────────
TEXT_FIXES = [
    Fix(2, "2", "as though time spent doing something",
        "many people feel guilty about leisure, as though time spent doing something",
        "Отрывок «as though time spent…» не давал предложению главной части после "
        "«In a world where free time is increasingly scarce,». Добавлено «many people feel guilty about leisure,»."),
    Fix(3, "2", "which was once regarded as a relatively straightforward regulatory measure",
        "is expected to double within the next two decades",
        "Лишний отрывок «which was once regarded…» тоже подходил к пропуску 6. Заменён на отрывок, "
        "который никуда не подходит."),
    Fix(4, "2", "although several governments have since introduced cooling-off periods for certain online transactions",
        "have since introduced cooling-off periods for certain online transactions",
        "Лишний отрывок «although several governments…» тоже подходил к пропуску 4. Убрано начало, "
        "теперь он никуда не подходит."),
    Fix(6, "2", "Nevertheless, most technology firms have voluntarily adopted comprehensive ethical guidelines.",
        "As a result, the number of such accidents has fallen sharply in recent years.",
        "Лишнее предложение «Nevertheless, most technology firms…» тоже подходило к пропуску 6. "
        "Заменено на предложение, которое противоречит тексту."),
    Fix(4, "3", "12. According to the first paragraph, the British high street",
        "12. According to the text, the British high street",
        "Вопрос 12: причины упадка названы во втором абзаце, а не в первом. «According to the first "
        "paragraph» → «According to the text»."),
    # Grammar: wording and teacher keys
    Fix(3, "4A", "2. continues … will lose (1st conditional)",
        "2. continues … will lose / will have lost (1st conditional)",
        "Ключ №2: с «by 2050» верно и will have lost."),
    Fix(4, "4A", "7. could not be detected (modal passive)",
        "7. were not detected / could not be detected (past simple passive / modal passive)",
        "Ключ №7: подходит и were not detected."),
    Fix(5, "4B", "3. is forcing / has forced", "3. forces / is forcing / has forced",
        "Ключ №3: подходит и forces."),
    Fix(5, "4B", "7. holds / brings", "7. holds",
        "Ключ №7: brings — не форма глагола hold из скобок."),
    Fix(6, "4A", r'"([^"_]*?)\s+_{5,}\s+\(([^/()]+?)\s*/\s*[a-z]+\)\s+', r'"\1 \2 ',
        "Part A: в прямой речи вместо слов стояли пропуски с подсказками вида «(will launch / announce)», "
        "хотя задание — пересказать фразу. Фразы восстановлены целиком.", regex=True),
    Fix(6, "4A", "8. The project manager requested that he/she (should) send them the data by Friday.",
        "8. The project manager asked/requested him/her to send them the data by Friday.",
        "Ключ №8: естественнее asked/requested him/her to send."),
    Fix(7, "4A", "(relative pronoun + clause)  was founded", "(relative pronoun)  was founded",
        "№3: подсказка «relative pronoun + clause» не подходила: придаточное уже дано."),
    Fix(7, "4A", "The headmistress  _____________   (relative pronoun + clause)  to I addressed",
        "The headmistress to  _____________   (relative pronoun)  I addressed",
        "№6: пропуск стоял перед to («…(gap) to I addressed»). Теперь «to ___ I addressed»."),
    Fix(8, "4A", "(modal)  believed everything", "(modal)  believe everything",
        "№4: в тексте стояло believed, а ключ — shouldn't believe (совет). Исправлено на believe."),
    Fix(8, "4A", "5 – could / may / might have been (strong possibility)",
        "5 – must / could / may / might have been (deduction)",
        "Ключ №5: «too perfect to be real» — уверенный вывод, главный ответ must have been."),
    Fix(11, "4A", "2a. I called her as an experiment/attempt (it may not have worked). / 2b. I made an effort to call her (it was difficult).",
        "2a. I called her as one possible way of solving a problem, to see if it would help. / 2b. I made an effort to call her, but it may not have worked (e.g. she didn’t answer).",
        "Ключ Part B 2: уточнено различие tried calling / tried to call."),
    Fix(12, "4B", "4. will be wearing (future continuous — predicted ongoing situation at a future time)",
        "4. will be wearing / will wear (future continuous — predicted ongoing situation at a future time)",
        "Ключ №4: подходит и will wear."),
    # Task 38: plan and role cards
    Fix(6, "38", "project on Fields of science", "project on fields of science", "Строчная буква в теме проекта."),
    Fix(8, "38", "project on Sources of news", "project on sources of news", "Строчная буква в теме проекта."),
    Fix(9, "38", "project on Eating habits of teenagers", "project on eating habits of teenagers",
        "Строчная буква в теме проекта."),
    Fix(10, "38", "project on Leisure activities involving the arts", "project on leisure activities involving the arts",
        "Строчная буква в теме проекта."),
    Fix(6, "38", "—  make an opening statement and indicate what your project is about;\n\n"
                 "—  present 2–3 facts from the survey and explain one of them;\n\n"
                 "—  compare two of the options in the survey and explain the difference;\n\n"
                 "—  outline a problem that can arise with studying science and suggest a way of solving it;\n\n"
                 "—  draw a conclusion giving your personal opinion on the role of science and technology in modern life.",
        "—  make an opening statement on the subject of the project;\n\n"
        "—  select and report 2–3 facts;\n\n"
        "—  make 1–2 comparisons where relevant and give your comments;\n\n"
        "—  outline a problem that can arise with studying science and suggest a way of solving it;\n\n"
        "—  conclude by giving and explaining your opinion on the role of science and technology in modern life.",
        "План задания 38 приведён к формулировкам ЕГЭ (как в других юнитах), темы пунктов 4–5 сохранены."),
    *[
        Fix(unit, "38",
            "—  Paragraph 1 — Introduction (~30 words): State the project topic. Mention you found survey data. "
            "Name the country, audience and data format.\n\n"
            "—  Paragraph 2 — Facts (~40 words): Report 2–3 facts from the table WITH exact percentages. "
            "Integrate the survey question into your text.\n\n"
            "—  Paragraph 3 — Comparison + Comment (~50 words): Compare two options using a comparative "
            "construction. Comment on the FIRST option you introduce.\n\n"
            f"—  Paragraph 4 — Problem + Solution (~50 words): Identify a real problem related to {old_topic}. "
            "Propose a specific, realistic solution.\n\n"
            "—  Paragraph 5 — Conclusion (~30 words): Give your personal opinion on the topic. Justify it.",
            "—  make an opening statement on the subject of the project;\n\n"
            "—  select and report 2–3 facts;\n\n"
            "—  make 1–2 comparisons where relevant and give your comments;\n\n"
            f"—  outline a problem that can arise with {problem} and suggest a way of solving it;\n\n"
            f"—  conclude by giving and explaining your opinion on {opinion}.",
            "Вместо плана ЕГЭ стояли указания по абзацам из карточек ролей, а у пункта 5 не было темы "
            "(подсказка «use the EXACT wording from plan point 5» не работала). Вставлен план ЕГЭ; "
            f"тема вывода: «{opinion}».")
        for unit, old_topic, problem, opinion in (
            (8, "news sources", "getting reliable information from news sources",
             "the most reliable source of news for teenagers"),
            (9, "eating habits", "making healthy food choices as a teenager",
             "the importance of healthy eating habits for teenagers"),
            (10, "teenagers and the arts", "access to cultural and artistic activities for teenagers",
             "the importance of the arts in teenagers’ lives"),
        )
    ],
    *[
        Fix(unit, "38", "—  make 1–2 comparisons where relevant\n",
            "—  make 1–2 comparisons where relevant and give your comments\n",
            "План: добавлено «and give your comments», как в ЕГЭ.")
        for unit in (11, 12)
    ],
    Fix(11, "38", "Identify a real problem related to a problem that one can face when choosing a career.",
        "Identify a real problem that one can face when choosing a career.",
        "Карточка ученика B: убран повтор «a problem related to a problem»."),
    Fix(12, "38", "Identify a real problem related to a problem that one can face when designing an ideal home.",
        "Identify a real problem that one can face when designing an ideal home.",
        "Карточка ученика B: убран повтор «a problem related to a problem»."),
    # Speaking pairwork templates
    Fix(6, "pair", "different** type of technology at home", "different** types of technology at home",
        "Шаблон: type → types."),
    *[
        Fix(unit, "pair", topic, replacement, f"Шаблон голосового сообщения: вместо «{topic}» — «{replacement}».",
            block="**Point")
        for unit, topic, replacement in (
            (11, "what aspect of work and household chores is the most challenging for modern people", "types of work"),
            (12, "which is more important for self-expression: fashion choices or home design",
             "approaches to self-expression"),
        )
    ],
    Fix(11, "pair", "**Personally, I would prefer** [way 1 or way 2] **because**",
        "**Personally, I think that the most challenging aspect of work and household chores for modern people is** "
        "[…] **because**",
        "Шаблон, пункт 4: формулировка как в задании (what aspect … is the most challenging).", block="**Point"),
    Fix(12, "pair", "**Personally, I would prefer** [way 1 or way 2] **because**",
        "**Personally, I think that** [fashion choices / home design] **is more important for self-expression because**",
        "Шаблон, пункт 4: формулировка как в задании (which is more important for self-expression).",
        block="**Point"),
]

# ── word formation: (unit, set, gap) → (text old, text new, base, answers, note) ─
FORMATION_FIXES = {
    (2, "B", "1"): ("sport builds or damages [[1]]  in young people", "sport is [[1]]  or harmful to young people",
                    "BENEFIT", ["beneficial"],
                    "№1: CHARACTER → character — слово не меняется. Новый пропуск: «is (BENEFIT) or harmful» → beneficial."),
    (5, "B", "2"): (None, None, "CONTEND", ["contentious"],
                    "№2: contentious образовано от CONTEND, а не от CONTENT."),
    (7, "B", "5"): (None, None, "STANDARD", ["standardised", "standardized"],
                    "№5: standardised образовано от STANDARD, а не от STAND."),
    (8, "A", "1"): ("The growing [[1]]  of social media on public opinion",
                    "The increasingly [[1]]  role of social media in shaping public opinion",
                    "INFLUENCE", ["influential"],
                    "№1: INFLUENCE → influence — слово не меняется. Новый пропуск: «The increasingly (INFLUENCE) role» → influential."),
    (8, "B", "4"): (None, None, "SENSATION", ["sensational"],
                    "№4: sensational образовано от SENSATION, а не от SENSE."),
    (10, "A", "7"): (None, None, "LOW", ["lowering"],
                     "№7: «a shallowing of standards» — редкое слово. Новый ответ: (LOW) → lowering."),
}

# Extra answers the key should also accept.
FORMATION_EXTRA = {
    (5, "A", "5"): ["troubling"],
    (10, "A", "1"): ["exclusiveness"],
}

# ── vocabulary choice: (unit, set, gap) → {wrong option that also fits: replacement} ─
_OPTION_TABLE = """
1A1 puzzling=puzzled; confusing=confused; bewildering=bewildered
1A3 develops=deploys; grows=unwraps
1A6 taking up=taking in
1B1 backbone=mainland; pillar=maintenance; foundation=mainline
1B2 draw up=draw out; work out=work off
1B4 available=affordable; reachable=achievable; attainable=admissible
1B5 sole=solitary
1B6 progress=proceed; increase=enlarge
1B7 simplifying=streaming; smoothing=strengthening; easing=straightening
2A1 attracted=taken
2A2 draw=take; bind=lead
2A4 undo=underlie
2A6 mood=mode
2A7 come=turn
2B4 decrease=fall; lessen=descend
2B5 praises=flatters; celebrates=boasts
2B6 opposition=resistant; defiance=resistible; rebellion=resisted
3A5 breed=feed
3B2 baseline=backbone
3B7 diminish=deprive
4A1 leap=lift
4A3 widened=spread; broadened=lengthened
4A4 visible=visual; obvious=outspoken
4A5 startling=alarmed; shocking=worried; astonishing=frightened
4A7 alone=self
4B4 threaten=menace; jeopardise=corrupt
4B7 relabel=rebound
5A1 highly=boldly
5A2 division=dissent; separation=dispute
5A4 specifically=partially; notably=peculiarly
5A5 train=tutor
5A6 Whereas=Unless
5A7 prevent=refract
5B2 sparked=flared
5B3 decreased=minimised
5B5 enabling=lending; allowing=letting; permitting=admitting
5B6 revision=overview; amendment=overtake; alteration=overlook
6A1 tense=tensile
6A3 merely=barely; purely=purposely; only=hardly
6A4 worsened=exaggerated; deepened=aggregated
6A5 exposed=objected; submitted=rejected
6A6 Nevertheless=Whereas
6B1 technical=technician; digital=technique
6B5 unexpected=unprepared
6B6 inappropriate=inattentive
7A1 carried=raced
7A2 weakened=underlined; decreased=undertaken; lowered=underwent
7A5 doubt=control; question=reach; debate=repair
7A7 drop=lose; lag=miss; trail=fail
7B1 extension=extent
7B2 rejected=deprived
7B3 hesitant=reliant; unwilling=relevant; resistant=reluctance
7B4 permitted=admitted
7B5 reproduce=repay
7B6 connection=interference; communication=intersection; association=interruption
7B7 mixed=melted
8A2 captured=highlighted; seized=heightened
8A4 undertook=overtook
8A6 diminish=deny; lessen=lower
8A7 interact=interfere
8B1 tense=tender
8B3 unseen=unseated
8B4 erased=blurted; removed=bleached; broken=blasted
8B5 spread=broaden; distribute=broach
8B6 inspection=inscription; review=rescue
8B7 important=relieved; significant=reliant; essential=reluctant
9A1 aware=awake; mindful=mindless
9A2 depended=deployed; counted=consisted
9A3 guarantee=endure
9B1 risen=arisen
9B2 limited=conferred; restricted=confounded
9B3 part=post
9B4 motivated=inspected; encouraged=insisted; persuaded=instilled
9B6 depend=deduce; count=consist; lean=learn
9B7 progressively=progressive
10A5 assumes=absorbs; accepts=admits
10B2 earned=taken; won=made
10B3 quantity=number
10B6 compelled=compiled
10B7 cooperate=corrode
11A6 grows=grounds; flows=steps
11B2 converted=contrasted; shifted=adopted
11B3 ignorant=neglectful; pessimistic=reluctant
11B4 method=matter
11B5 enforced=exposed; applied=complied
11B6 protest=protection
11B7 abandon=surround; release=relieve
12A1 ceasing=abiding; halting=abetting
12A2 laughed=scuffed; giggled=scolded; chuckled=scorned
12A6 close=clog; bridge=brace
12A7 copy=mock
12B1 ignited=ignored
12B6 finish=halt
"""


def _option_fixes() -> dict[tuple[int, str, str], dict[str, str]]:
    fixes = {}
    for line in _OPTION_TABLE.strip().splitlines():
        code, pairs = line.split(" ", 1)
        unit, letter, gap = re.fullmatch(r"(\d+)([AB])(\d)", code).groups()
        fixes[int(unit), letter, gap] = dict(pair.split("=") for pair in pairs.split("; "))
    return fixes


OPTION_FIXES = _option_fixes()


# ── Speaking Task 4 photos that did not fit the task (checked 11.12.2026) ─────
# (unit, picture number on the pairwork page: 1–2 Student A, 3–4 Student B) → new caption.
# The photo itself is <DOCX folder>/photos/uNN_K.jpg (free Pexels photos, chosen with the owner).
PHOTO_REPLACEMENTS = {
    (1, 3): "Travelling by train",
    (1, 4): "Exploring nature on foot — a hiking trip",
    (5, 3): "Living in a student hostel",
    (5, 4): "Living in a family house in the suburbs",
    (6, 4): "Using a tablet at home — following a recipe",
    (7, 3): "Studying together in a library",
    (7, 4): "Studying online — a lesson on a laptop",
    (8, 4): "Watching the news on TV at home",
    (9, 3): "A home-cooked family dinner",
    (10, 2): "Going to a live concert",
    (10, 3): "Visiting an art gallery",
    (10, 4): "Watching a film at the cinema",
    (11, 2): "Household chores — vacuuming the living room",
    (11, 4): "Household chores — washing the dishes",
    (12, 2): "Home design — painting the walls of your room",
    (12, 3): "Fashion — trying on clothes",
    (12, 4): "Home design — decorating a room together",
}

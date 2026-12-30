"""bot-bridge (infra/bot-bridge/bridge.py): what it agrees to send for the platform.
Telegram and the platform are replaced by fakes: nothing leaves the machine."""

import importlib.util
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parents[3] / "infra" / "bot-bridge" / "bridge.py"
BASE = "https://app.alexmentor.ru"
TOKEN = "abc123:" + "x" * 30


@pytest.fixture(scope="module")
def bridge():
    spec = importlib.util.spec_from_file_location("bridge", BRIDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


STUDENTS = {"ege": {111}, "ielts": {222}}
SECRETS = {"ege": {"token": TOKEN, "teacher": "999"}, "ielts": {"token": "", "teacher": ""}}
LINK = BASE + "/invite/" + "A" * 43


def test_compose_accepts_only_our_students_and_our_links(bridge):
    token, chat, text = bridge.compose(
        {"bot": "ege", "kind": "invite", "telegram_id": 111, "url": LINK}, BASE, STUDENTS, SECRETS
    )
    assert token == TOKEN and chat == "111" and LINK in text and "14 дней" in text
    login = BASE + "/login/link/" + "b-_9" * 8
    assert (
        login
        in bridge.compose(
            {"bot": "ege", "kind": "login", "telegram_id": 111, "url": login}, BASE, STUDENTS, SECRETS
        )[2]
    )

    refused = [
        ({"bot": "ege", "kind": "invite", "telegram_id": 222, "url": LINK}, "ученика нет"),  # not this bot's
        (
            {
                "bot": "ege",
                "kind": "invite",
                "telegram_id": 111,
                "url": "https://evil.example/invite/" + "A" * 43,
            },
            "ссылка",
        ),
        (
            {"bot": "ege", "kind": "invite", "telegram_id": 111, "url": BASE + "/login/link/" + "A" * 43},
            "ссылка",
        ),
        ({"bot": "ege", "kind": "invite", "telegram_id": 111, "url": LINK + " go to evil.example"}, "ссылка"),
        ({"bot": "ege", "kind": "promo", "telegram_id": 111, "url": LINK}, "неизвестный"),
        ({"bot": "avito", "kind": "invite", "telegram_id": 111, "url": LINK}, "неизвестный"),
        ({"bot": "ielts", "kind": "invite", "telegram_id": 222, "url": LINK}, "нет токена"),
        ({"bot": "ege", "kind": "test", "telegram_id": 111}, "нет чата"),  # tests go only to the teacher
    ]
    for msg, why in refused:
        res = bridge.compose(msg, BASE, STUDENTS, SECRETS)
        assert isinstance(res, str) and why in res, (msg, res)

    token, chat, text = bridge.compose(
        {"bot": "ege", "kind": "test", "telegram_id": 0}, BASE, STUDENTS, SECRETS
    )
    assert chat == "999" and "Проверка связи" in text


def test_outbox_round_trip(bridge, monkeypatch):
    calls, sent = [], []
    queue = [
        [
            {"id": 1, "bot": "ege", "kind": "invite", "telegram_id": 111, "url": LINK},
            {"id": 2, "bot": "ege", "kind": "invite", "telegram_id": 555, "url": LINK},
        ],
        [],
    ]

    def fake_call(env, path, payload):
        calls.append((path, payload))
        return {"messages": queue.pop(0) if queue else []}

    def fake_send(token, chat, text):
        sent.append(chat)
        return True, ""

    monkeypatch.setattr(bridge, "call", fake_call)
    monkeypatch.setattr(bridge, "telegram_send", fake_send)
    monkeypatch.setattr(bridge, "bot_students", lambda d: STUDENTS)
    monkeypatch.setattr(bridge, "bot_secrets", lambda e: SECRETS)
    monkeypatch.setattr(bridge, "log", lambda m: None)
    state = {"pending_results": [{"id": 7, "ok": True, "error": ""}]}
    bridge.run_outbox({"PLATFORM_URL": BASE, "BOTS_DATA_DIR": ""}, state)

    assert sent == ["111"]  # the unknown student got nothing
    assert calls[0] == ("/outbox", {"results": [{"id": 7, "ok": True, "error": ""}]})  # last run's report
    report = calls[1][1]["results"]
    assert report[0] == {"id": 1, "ok": True, "error": ""}
    assert report[1]["id"] == 2 and report[1]["ok"] is False
    assert state["pending_results"] == []


def test_outbox_keeps_results_when_the_platform_is_down(bridge, monkeypatch):
    def down(env, path, payload):
        raise OSError("down")

    monkeypatch.setattr(bridge, "call", down)
    monkeypatch.setattr(bridge, "log", lambda m: None)
    state = {"pending_results": [{"id": 3, "ok": True, "error": ""}]}
    bridge.run_outbox({"PLATFORM_URL": BASE, "BOTS_DATA_DIR": ""}, state)
    assert state["pending_results"] == [{"id": 3, "ok": True, "error": ""}]  # reported next minute


def test_reminders_take_a_date_and_a_link_only(bridge):
    def text(kind, url, tg=111, **data):
        m = {"bot": "ege", "kind": kind, "telegram_id": tg, "url": url, "data": data or None}
        return bridge.compose(m, BASE, STUDENTS, SECRETS)

    hw = BASE + "/a/42"
    assert "до 29.12, 23:59" in text("hw_new", hw, when="29.12, 23:59")[2]
    assert "Сдать до" not in text("hw_new", hw)[2]
    assert "Завтра срок" in text("hw_due", hw, when="29.12, 23:59")[2]
    assert hw in text("hw_nudge", hw)[2]
    assert "вт 29.12, 18:00" in text("slot_moved", BASE + "/", when="вт 29.12, 18:00")[2]
    for refused in (
        text("hw_due", hw),  # no date
        text("hw_new", hw, when="29.12, 23:59 evil.example"),
        text("slot_moved", BASE + "/", when="завтра"),
        text("hw_nudge", BASE + "/a/42/../../evil"),
        text("hw_nudge", "https://evil.example/a/42"),
        text("hw_nudge", hw, tg=222),  # a student of the other bot
        text("hw_new_open", hw),  # a wording, not a kind
    ):
        assert isinstance(refused, str), refused


def test_week_report_goes_to_the_teacher_only(bridge):
    data = {
        "week": "21.12–27.12",
        "lines": [
            {"name": "Анна", "lessons": 3, "owed": {"RUB": 360000, "USD": 2050}},
            {"name": "Мастер evil.example/x", "lessons": 12, "owed": {}},
        ],
        "unmarked": 2,
        "no_rate": 0,
    }
    m = {"bot": "ege", "kind": "week_report", "telegram_id": 0, "url": BASE + "/pay?week=2026-12-21"}
    _, chat, text = bridge.compose({**m, "data": data}, BASE, STUDENTS, SECRETS)
    assert chat == "999"
    assert "Анна: уроков 3, к выплате 3 600 ₽ + 20.50 $" in text
    assert "evil.example" not in text and "Не отмечено занятий: 2" in text and "без ставки" not in text
    assert "чат" in bridge.compose({**m, "telegram_id": 111, "data": data}, BASE, STUDENTS, SECRETS)
    assert isinstance(bridge.compose(m, BASE, STUDENTS, SECRETS), str)


def test_the_master_reads_the_texts_the_bridge_sends(bridge):
    from app.reminders import TEXTS

    assert {k: bridge.TEMPLATES[k] for k in TEXTS} == TEXTS


def test_payments_are_read(bridge, tmp_path):
    import sqlite3

    con = sqlite3.connect(tmp_path / "bot.db")
    con.executescript("""
        create table students (id integer primary key, telegram_id integer, full_name text);
        create table payments (id integer primary key, student_id integer, amount integer, plan text,
                               confirmed integer, confirmed_at text, created_at text);
        insert into students values (1, 111, 'Аня');
        insert into payments values (1, 1, 9000, 'm', 1, '2026-12-20 10:00:00', '2026-12-19 10:00:00');
        insert into payments values (2, 1, 9000, 'm', 0, null, '2026-12-21 10:00:00');
        create table payment_archive (id integer primary key, telegram_id integer, student_name text,
            inn text, amount integer, confirmed_at text, method text, archived_at text);
        insert into payment_archive values (1, 333, 'Ушедший', '7700', 4000, '2026-10-01 10:00:00', 'x', '');
    """)
    con.close()
    con = sqlite3.connect(tmp_path / "shared_payments.db")
    con.executescript("""
        create table payments (id integer primary key, student_name text, telegram_id integer,
            amount_rub integer, source text, status text, payment_date text);
        insert into payments values (5, 'X', 222, 2500, 'ielts', 'confirmed', '2026-12-23');
    """)
    con.close()
    tables, _ = bridge.read_tables(str(tmp_path))
    assert tables["ege.payments"] == [
        {"id": 1, "telegram_id": 111, "name": "Аня", "amount_rub": 9000, "paid_at": "2026-12-20 10:00:00"}
    ]
    gone = tables["ege.payment_archive"][0]  # a student deleted from the bot: the money stays
    assert gone["name"] == "Ушедший" and gone["amount_rub"] == 4000 and "inn" not in gone
    assert tables["shared.payments"][0]["paid_at"] == "2026-12-23"
    assert tables["shared.payments"][0]["name"] == "X"

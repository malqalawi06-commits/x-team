"""Students ask human advisors, who must never learn who is asking."""
import re
import sqlite3

import pytest

from app import create_app, db
from tests.test_journey import SARA, confirmed, generate, publish, text  # noqa: F401


def adopt(client):
    page = generate(client, SARA)
    key = re.search(r'name="schedule" value="([^"]+)"', page.text)[1]
    client.post("/schedules", data={"schedule": key})


def ask(client, note="هل هذا الجدول مناسب؟", major="علم الحاسوب"):
    return client.post("/advisor", data={"major": major, "note": note}, follow_redirects=True)


def test_an_advisor_sees_only_major_schedule_and_note(confirmed, login):  # noqa: F811
    assert "اعتمد جدولًا أولًا" in confirmed.get("/advisor").text
    adopt(confirmed)
    assert 'value="علم الحاسوب"' in confirmed.get("/advisor").text  # read from the plan
    page = ask(confirmed, "أنا Sara Ahmad ورقمي s1، هل الجدول مناسب؟ معي s-1")
    assert "أخفينا اسمك" in page.text and "ينتظر الرد" in page.text
    advisor = login("adv1", "First Advisor", role="advisor")
    inbox = advisor.get("/advisor/inbox")
    shown = text(inbox)
    assert "علم الحاسوب" in shown and "هل الجدول مناسب" in shown and "15 ساعة" in shown
    for secret in ("Sara", "Ahmad", "s1", "s-1", "2.85", "2.87", "user_id"):
        assert secret not in inbox.text, secret
    with advisor:
        advisor.get("/")
        assert set(db.open_requests()[0]) == {"id", "major", "sections", "note", "created_at",
                                              "reply", "replied_at"}


def test_the_first_reply_closes_the_question_for_everyone(confirmed, login):  # noqa: F811
    adopt(confirmed)
    ask(confirmed)
    assert "لديك سؤال ينتظر" in ask(confirmed, "سؤال ثان").text
    one, two = login("adv1", role="advisor"), login("adv2", role="advisor")
    url = re.search(r'action="(/advisor/inbox/\d+)"', two.get("/advisor/inbox").text)[1]
    assert url in one.get("/advisor/inbox").text
    assert "اكتب الرد" in one.post(url, data={"reply": " "}, follow_redirects=True).text
    assert "أُرسل ردك" in one.post(url, data={"reply": "نعم، مناسب"}, follow_redirects=True).text
    for advisor in (one, two):
        assert "لا توجد أسئلة" in advisor.get("/advisor/inbox").text
    late = two.post(url, data={"reply": "رد متأخر"}, follow_redirects=True)
    assert "لم يعد مفتوحًا" in late.text
    page = confirmed.get("/advisor").text
    assert "نعم، مناسب" in page and "رد متأخر" not in page
    assert "adv1" not in page
    ask(confirmed, "سؤال جديد")  # a new one can be sent now
    assert "سؤال جديد" in two.get("/advisor/inbox").text
    confirmed.post("/advisor/withdraw")
    assert "سؤال جديد" not in two.get("/advisor/inbox").text


def test_roles_are_kept_apart(confirmed, login):  # noqa: F811
    adopt(confirmed)
    ask(confirmed, "سؤال خاص")
    advisor, other, admin = login("a", role="advisor"), login("b"), login("c", role="admin")
    for path in ("/record/review", "/courses", "/schedules", "/advisor", "/admin/data", "/guide"):
        assert advisor.get(path).status_code == 403
    for client in (confirmed, other, admin):
        assert client.get("/advisor/inbox").status_code == 403
        assert client.post("/advisor/inbox/1", data={"reply": "x"}).status_code == 403
    assert "سؤال خاص" not in other.get("/advisor").text
    other.post("/advisor/withdraw")
    assert "سؤال خاص" in advisor.get("/advisor/inbox").text
    assert advisor.get("/start").location == "/advisor/inbox"
    # Nobody can sign up as an advisor.
    client = confirmed.application.test_client()
    client.post("/signup", data={"number": "fake1", "name": "Fake One", "password": "12345678",
                                 "again": "12345678", "role": "advisor"})
    assert client.get("/advisor/inbox").status_code == 403


def test_deleting_my_plan_deletes_my_questions(confirmed, login):  # noqa: F811
    adopt(confirmed)
    ask(confirmed)
    confirmed.post("/record/delete")
    assert "لا توجد أسئلة" in login("a", role="advisor").get("/advisor/inbox").text


def test_a_database_from_before_advisors_keeps_its_users(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, number TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('student', 'admin')),
            password_hash TEXT NOT NULL);
        CREATE TABLE records (user_id INTEGER PRIMARY KEY REFERENCES users(id), body TEXT);
        INSERT INTO users VALUES (7, 'n7', 'Seven', 'student', 'hash');
        INSERT INTO records VALUES (7, '{}');""")
    old.close()
    for _ in range(2):  # starting again changes nothing
        create_app({"DATABASE": str(path), "SECRET_KEY": "x"})
    new = sqlite3.connect(path)
    assert new.execute("SELECT * FROM users").fetchall() == [(7, "n7", "Seven", "student", "hash")]
    assert not new.execute("PRAGMA foreign_key_check").fetchall()
    new.execute("INSERT INTO users VALUES (8, 'a', 'A', 'advisor', 'h')")
    with pytest.raises(sqlite3.IntegrityError):
        new.execute("INSERT INTO users VALUES (9, 'b', 'B', 'boss', 'h')")

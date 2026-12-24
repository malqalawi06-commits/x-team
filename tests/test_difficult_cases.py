"""Files and requests that go wrong in real life, sent through the website."""
import csv
import re
from html import unescape
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from app import db
from app.models import Course, Section
from tests.test_journey import MAIN, SECOND, confirm, confirmed, generate, publish, send, text  # noqa: F401

DATA = Path(__file__).resolve().parents[1] / "data"


def png(size=(900, 700), color="white", kind="PNG"):
    out = BytesIO()
    Image.new("RGB", size, color).save(out, kind)
    return out.getvalue()


def locked_pdf():
    document = pymupdf.open()
    document.new_page().insert_text((50, 50), "1910011100 B")
    return document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")


def blank_pdf():
    document = pymupdf.open()
    document.new_page()
    return document.tobytes()


@pytest.mark.parametrize("lang", ["ar", "en"])
@pytest.mark.parametrize("name, data", [
    ("blank.png", png()), ("tiny.png", png((3, 3))), ("bitmap.png", png(kind="BMP")),
    ("photo.jpg", png(color="navy", kind="JPEG")), ("locked.pdf", locked_pdf()),
    ("blank.pdf", blank_pdf()), ("photo.pdf", png()), ("noextension", png()),
])
def test_files_that_are_not_a_plan(publish, login, name, data, lang):  # noqa: F811
    publish()
    client = login("d1")
    client.post(f"/language/{lang}")
    page = client.post("/record/upload", data={"plan": (BytesIO(data), name)},
                       follow_redirects=True)
    assert page.status_code == 200
    assert re.search(r'<p class="notice ?"', page.text)
    with client:
        client.get("/")
        assert not (db.load_my_record() and db.load_my_record().courses)


def test_a_file_that_is_too_large(publish, login):  # noqa: F811
    publish()
    client = login("d2")
    page = client.post("/record/upload", data={"plan": (BytesIO(b"x" * 11_000_000), "a.pdf")})
    assert page.status_code == 413 and "10" in text(page)
    client.post("/language/en")
    assert "10 MB" in client.post(
        "/record/upload", data={"plan": (BytesIO(b"x" * 11_000_000), "a.pdf")}).text


def test_a_strong_student_asks_for_21_hours(publish, login):  # noqa: F811
    publish()
    client = login("d3")
    page = send(client, "/record/upload", "plan", DATA / "plans/s1002-plan.pdf")
    assert "3.45" in page.text and "3.40" not in page.text and ">79<" in page.text
    assert confirm(client).location == "/courses"
    page = text(generate(client, "I want 21 hours", "en"))
    assert "You asked for 21 hours. The best possible is" in page
    assert "advisor's approval, which has not been given" not in page
    # Work in progress is said, never assumed.
    courses = text(client.get("/courses"))
    assert "Conditional" in courses


def test_legacy_overload_cannot_be_confirmed(app, publish, login):
    publish()
    extra = [Course(code=f"QA{i}", name=f"Course {i}", credits=3, difficulty=1)
             for i in range(7)]
    sections = [Section(course_code=c.code, section_id="1", name=c.name, credits=c.credits)
                for c in extra]
    with app.app_context():
        db.save_catalog(db.load_catalog() + extra)
        db.save_timetable(sections)
    student = login("overload-student")
    send(student, "/record/upload", "plan", DATA / "plans/s1002-plan.pdf")
    assert confirm(student).location == "/courses"
    page = generate(student, "I want 21 hours", "en")
    keys = re.findall(r'name="schedule" value="([^"]+)"', page.text)
    assert keys and max(len(key.split(",")) for key in keys) == 6
    old_keys = [(s.course_code, s.section_id) for s in sections]
    with student:
        student.get("/schedules")
        planning = db.load_my_planning()
        planning.chosen, planning.finalized = old_keys, True
        db.save_my_planning(planning)
    rejected = student.post("/review", data={"action": "confirm"}, follow_redirects=True)
    assert "The total is 21 hours. Your maximum is 18" in text(rejected)
    assert "Confirm this plan" not in text(rejected)
    with student:
        student.get("/review")
        assert not db.load_my_planning().finalized


def test_an_impossible_request(confirmed):  # noqa: F811
    page = text(generate(confirmed, "الأحد فاضي والاثنين فاضي والثلاثاء فاضي والأربعاء فاضي "
                                    "والخميس فاضي وبدي أخلص قبل الساعة 9"))
    assert "لا يوجد جدول يحقق كل شروطك" in page and "ما الذي يمكنك فعله" in page
    # What we recommend instead is never passed off as what was asked for.
    assert "يختلف عن طلبك" in page and "الخيار 2" not in page


def test_full_sections_are_never_used(publish, login):  # noqa: F811
    admin = publish()
    rows = list(csv.reader(MAIN[1].read_text(encoding="utf-8-sig").splitlines()))
    code = "1701081136"  # without this change it is in the best schedule
    at = rows[0].index("code")
    rows = [rows[0] + ["seats"]] + [r + ["0" if r[at] == code else ""] for r in rows[1:]]
    out = "\n".join(",".join(f'"{v}"' for v in row) for row in rows).encode()
    page = admin.post("/admin/data", data={"timetable": (BytesIO(out), "t.csv")},
                      follow_redirects=True)
    assert "تم قبول جدول الشعب" in page.text
    client = login("d4")
    send(client, "/record/upload", "plan", DATA / "plans/s1001-plan.pdf")
    confirm(client)
    page = generate(client, "بدي 15 ساعة")
    assert "الخيار 1" in page.text
    assert code not in page.text
    assert code in client.get("/courses").text


def test_text_from_students_and_files_is_never_run(confirmed):  # noqa: F811
    attack = "<script>alert(1)</script> {{ 7*7 }} '; DROP TABLE users;--"
    page = generate(confirmed, attack)
    page = confirmed.get("/preferences").text
    assert "<script>alert" not in page and "{{ 7*7 }}" in unescape(page)
    assert "<script>alert" not in confirmed.post("/guide", data={"question": attack}).text
    assert confirmed.get("/courses").status_code == 200


@pytest.mark.parametrize("path, data", [
    ("/preferences", {"action": "generate", "must_hours": "abc"}),
    ("/preferences", {"action": "generate", "must_hours": "-5", "must_day": "noday"}),
    ("/preferences", {"action": "save", "must_start": "99:99", "want_take": "nothing"}),
    ("/preferences", {"action": "generate", "must_start": "15:00", "must_end": "09:00"}),
    ("/preferences", {"action": "read", "text": ""}), ("/preferences", {"action": "x"}),
    ("/preferences", {"action": "read", "text": "م" * 5000}),
    ("/record/review", {"action": "save", "code0": "zzz", "grade0": "Q", "answer99": "x"}),
    ("/record/review", {}), ("/schedules", {}), ("/review", {"action": "confirm"}),
    ("/guide", {}), ("/guide", {"question": "س" * 5000}), ("/record/upload", {}),
])
def test_odd_form_values_never_crash(confirmed, path, data):  # noqa: F811
    reply = confirmed.post(path, data=data, follow_redirects=True)
    assert reply.status_code in (200, 400)


def test_switching_the_whole_dataset(confirmed, login):  # noqa: F811
    """The second university dataset replaces the first with no code change."""
    admin = login("admin", role="admin")
    for kind, path in zip(("catalog", "timetable"), SECOND):
        send(admin, "/admin/data", kind, path)
    client = login("d5")
    page = send(client, "/record/upload", "plan", DATA / "report-sample/plan-report.pdf")
    assert "2.83" in page.text
    old = send(client, "/record/upload", "plan", DATA / "plans/s1001-plan.pdf")
    assert old.status_code == 200 and "notice" in old.text

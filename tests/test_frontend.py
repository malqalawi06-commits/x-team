"""Web boundary tests. Exercise real team readers and isolate remote/backend calls."""

from io import BytesIO
from pathlib import Path

import pytest
from groq import GroqError

from app import db
from app.ai.guide import get_article
from app.files.plan import build_record
from app.files.tables import BadFile, read_catalog, read_timetable
from app.models import Meeting, Schedule, ScheduleResult, Section, StudentRecord
from app.routes import student

DATA = Path(__file__).resolve().parents[1] / "data"


def upload(client, kind, path):
    return client.post(
        "/plan" if kind == "plan" else "/admin/data",
        data={kind: (BytesIO(path.read_bytes()), path.name)},
        follow_redirects=True,
    )


@pytest.mark.parametrize(
    "folder,filename,untimed",
    [
        (DATA, "timetable_2026-2.csv", 16),
        (DATA / "report-sample", "timetable.csv", 2),
    ],
)
def test_uploads_and_rejection_preserve_the_last_table(
    app, login, folder, filename, untimed
):
    catalog = read_catalog((folder / "catalog.csv").read_bytes())
    sections = read_timetable((folder / filename).read_bytes(), catalog)
    assert sum(not s.meetings for s in sections) == untimed
    if folder == DATA:
        assert {80, 90} <= {c.min_completed_hours for c in catalog}
        assert any(s.course_code not in {c.code for c in catalog} for s in sections)
    else:
        assert {0, None} <= {s.seats for s in sections}
        assert all(not c.corequisites for c in catalog)
    admin = login("admin", role="admin")
    assert "تم رفع الملف" in upload(admin, "catalog", folder / "catalog.csv").text
    assert "تم رفع الملف" in upload(admin, "timetable", folder / filename).text
    error = upload(admin, "timetable", folder / "catalog.csv")
    assert "جدول الشعب غير صحيح" in error.text and "الأعمدة" in error.text
    with app.app_context():
        assert db.load_catalog() == catalog and db.load_timetable() == sections


@pytest.mark.parametrize("bad", [b"", b"bad,headers", b"\xff"])
def test_invalid_csv(bad):
    with pytest.raises(BadFile):
        read_catalog(bad)
    with pytest.raises(BadFile):
        read_timetable(bad, [])


@pytest.mark.parametrize(
    "folder,plan",
    [
        (DATA, "plans/s1001-plan.pdf"),
        (DATA / "report-sample", "plan-report.pdf"),
    ],
)
def test_upload_and_other_student_cannot_read_edit_or_delete(login, folder, plan):
    upload(login("admin", role="admin"), "catalog", folder / "catalog.csv")
    owner, other = login("owner"), login("other")
    with owner:
        result = upload(owner, "plan", folder / plan)
        assert result.status_code == 200
        record = db.load_my_record()
        assert record.courses and record.printed_gpa is not None
        assert "no-store" in result.headers["Cache-Control"]
        if folder != DATA:
            assert record.requirements and record.printed_gpa == 2.83
    assert str(record.printed_gpa) not in other.get("/plan?user_id=2").text
    assert other.get("/plan/2").status_code == 404
    other.post("/plan/edit", data={"user_id": "2", "drop0": "on"})
    other.post("/plan/delete", data={"user_id": "2"})
    with owner:
        owner.get("/plan")
        assert db.load_my_record() == record
    assert other.get("/courses").location == "/plan"
    assert other.get("/schedule").location == "/plan"


def test_apply_answers_before_recalculation_and_save(login, monkeypatch):
    upload(login("admin", role="admin"), "catalog", DATA / "catalog.csv")
    client = login("learner")

    def draft(data, filename, catalog):
        row = {
            "code": catalog[0].code,
            "grade": "?",
            "credits": str(catalog[0].credits),
            "name": "",
            "term": "2024-1",
        }
        return build_record([row], catalog)

    monkeypatch.setattr(student, "read_plan", draft)
    page = upload(client, "plan", DATA / "plans/s1001-plan.pdf")
    assert 'name="answer0"' in page.text
    client.post("/plan/confirm")
    assert client.get("/courses").location == "/plan"
    calls = []
    apply, save = student.apply_answers, db.save_my_record

    def answer(record, answers, catalog):
        calls.append("apply")
        return apply(record, answers, catalog)

    def totals(record):
        calls.append("totals")
        assert (
            record.courses[0].grade == "B" and record.courses[0].status == "completed"
        )
        return record.model_copy(
            update={"gpa": 3.0, "completed_hours": record.courses[0].credits}
        )

    def store(record):
        calls.append("save")
        assert record.gpa == 3.0 and not record.confirmed
        save(record)

    monkeypatch.setattr(student, "apply_answers", answer)
    monkeypatch.setattr(student, "calculate_totals", totals)
    monkeypatch.setattr(db, "save_my_record", store)
    with client:
        client.post("/plan/edit", data={"answer0": "B", "grade0": ""})
        assert calls == ["apply", "totals", "save"]
        assert db.load_my_record().gpa == 3.0


def test_schedule_view_uses_fields_not_json(login, monkeypatch):
    client = login("learner")
    record = StudentRecord(courses=[], confirmed=True)
    monkeypatch.setattr(student, "confirmed_record", lambda: record)
    section = Section(
        course_code="CS",
        section_id="A",
        credits=3,
        name="Algorithms",
        meetings=[Meeting(day="sun", start=570, end=630)],
    )
    plans = [
        Schedule(
            sections=[section],
            total_hours=3,
            reasons=["Sample reason"],
            unmet_preferences=["Sample preference"],
            sources=[get_article(9)],
        )
        for _ in range(3)
    ]
    monkeypatch.setattr(
        student, "build_schedules", lambda *args: ScheduleResult(schedules=plans)
    )
    result = client.post(
        "/schedule", data={"text": "15 hours, Thursday free if possible"}
    )
    for label in [
        "ما فهمته",
        "15 ساعة",
        "الخميس فارغ",
        "الخيار 3",
        "09:30",
        "10:30",
        "Algorithms",
        "Sample reason",
        "Sample preference",
        "المادة 9",
    ]:
        assert label in result.text
    assert "target_hours" not in result.text and "unmet_preferences" not in result.text


def test_guide_answer_empty_and_error_are_distinct(login, monkeypatch):
    client = login("learner")
    responses = iter([[get_article(6)], []])
    monkeypatch.setattr(student, "search_guide", lambda question: next(responses))

    def ask():
        return client.post("/guide", data={"question": "Prerequisites?"}).text

    assert "المادة 6" in ask()
    assert "لا توجد إجابة في دليل التسجيل" in ask()

    def fail(*args):
        raise GroqError("internal diagnostic")

    monkeypatch.setattr(student, "search_guide", fail)
    reply = ask()
    assert student.RETRY in reply and "لا توجد إجابة" not in reply
    assert "internal diagnostic" not in reply


def test_schedule_service_failure(app, login, monkeypatch):
    client = login("learner")
    app.config["GROQ_API_KEY"] = "fake"
    monkeypatch.setattr(
        student, "confirmed_record", lambda: StudentRecord(courses=[], confirmed=True)
    )

    def fail(*args):
        raise GroqError("internal diagnostic")

    monkeypatch.setattr(student, "understand_request", fail)
    reply = client.post("/schedule", data={"text": "15 hours"})
    assert student.RETRY in reply.text and "internal diagnostic" not in reply.text


def test_access_boundaries(app, login):
    anonymous, admin = app.test_client(), login("admin", role="admin")
    for method, path in [
        ("get", "/guide"),
        ("post", "/guide"),
        ("post", "/plan/edit"),
        ("post", "/plan/delete"),
        ("post", "/plan/confirm"),
        ("post", "/schedule"),
    ]:
        assert getattr(anonymous, method)(path).location == "/login"
        assert getattr(admin, method)(path).status_code == 403


def test_no_totals_are_invented_when_backend_is_missing(login, monkeypatch):
    def unavailable(*args):
        raise NotImplementedError

    monkeypatch.setattr(student, "calculate_totals", unavailable)
    monkeypatch.setattr(student, "build_schedules", unavailable)
    upload(login("admin", role="admin"), "catalog", DATA / "catalog.csv")
    client = login("learner")
    page = upload(client, "plan", DATA / "plans/s1001-plan.pdf")
    assert "حساب المعدل والساعات غير متاح" in page.text
    client.post("/plan/confirm")
    assert "حساب المعدل والساعات غير متاح" in client.get("/plan").text
    pending = client.post("/schedule", data={"text": "15 hours"})
    assert (
        "ما فهمته" in pending.text and "خدمة اقتراح الجداول غير متاحة" in pending.text
    )
    assert "الخيار 1" not in pending.text
    monkeypatch.setattr(
        student, "calculate_totals", lambda row: row.model_copy(update={"gpa": 3})
    )
    assert client.get("/schedule").location == "/plan"


@pytest.mark.parametrize("filename", ["s1001-plan.png", "s1003-plan.png"])
def test_local_ocr_keeps_review_required(filename):
    pytest.importorskip("winrt.windows.media.ocr")
    catalog = read_catalog((DATA / "catalog.csv").read_bytes())
    record = student.offline.pdf_record(
        (DATA / "plans" / filename).read_bytes(), catalog
    )
    assert record.courses and not record.confirmed
    assert any(q.id == "scan" and not q.answer for q in record.questions)

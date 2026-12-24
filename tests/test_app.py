from types import SimpleNamespace

from flask import g

from app import db
from app.ai import client as ai_client
from app.ai.privacy import redact
from app.models import CourseStatus, ScheduleRequest, StudentRecord, TakenCourse


def record(code, confirmed=False):
    course = TakenCourse(code=code, credits=3, grade="B", status=CourseStatus.COMPLETED)
    return StudentRecord(courses=[course], confirmed=confirmed)


def save_for(app, number, value):
    with app.app_context():
        g.user = db.get_db().execute(
            "SELECT * FROM users WHERE number = ?", (number,)
        ).fetchone()
        db.save_my_record(value)


def test_login_is_required(app):
    for path in ("/record/upload", "/record/review", "/courses", "/preferences",
                 "/schedules", "/review", "/guide", "/admin/data"):
        assert app.test_client().get(path).location == "/login"


def test_wrong_password(app, login):
    login("1")
    reply = app.test_client().post("/login", data={"number": "1", "password": "no"})
    assert reply.status_code == 200


def test_roles_are_checked_on_the_server(login):
    assert login("1").get("/admin/data").status_code == 403
    assert login("2", role="admin").get("/admin/data").status_code == 200


def test_students_see_only_their_own_record(app, login):
    first, second = login("1"), login("2")
    save_for(app, "1", record("CS101"))
    assert "CS101" in first.get("/record/review").text
    assert "CS101" not in second.get("/record/review", follow_redirects=True).text


def test_nothing_is_used_before_confirmation(app, login):
    student = login("1")
    save_for(app, "1", record("CS101"))
    for path in ("/courses", "/preferences", "/schedules", "/review"):
        assert student.get(path).location == "/record/review"
    student.post("/record/review", data={"action": "confirm"})
    assert student.get("/courses").status_code == 200


def test_redact_hides_name_and_number():
    text = redact("انا سارة احمد رقمي ٢٠٢٦-١٠٠١ وبدي 15 ساعة", "سارة أحمد", "20261001")
    assert "ساره" not in text and "احمد" not in text
    assert "2026" not in text and "1001" not in text
    assert "15" in text


def test_only_redacted_text_reaches_groq(app, monkeypatch):
    sent = {}
    empty = {
        "target_hours": None, "earliest_start": None, "latest_end": None,
        "free_days": [], "wanted_courses": [], "avoided_courses": [],
        "avoid_difficult": False,
    }
    answer = ScheduleRequest(conditions=empty, preferences=empty, not_understood=[])

    def create(**kwargs):
        sent.update(kwargs)
        message = SimpleNamespace(content=answer.model_dump_json())
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(ai_client, "Groq", lambda **_: fake)
    app.config["GROQ_API_KEY"] = "fake"
    with app.app_context():
        g.user = {"name": "Sara Ahmad", "number": "s1001"}
        assert ai_client.ask("Extract.", "I am Sara, S1001, 15 hours", ScheduleRequest) == answer
    assert "sara" not in str(sent["messages"]).lower()
    assert "1001" not in str(sent["messages"])


def test_groq_shape_has_no_optional_fields():
    """Groq strict mode rejects a schema with optional or extra fields."""
    schema = ScheduleRequest.model_json_schema()
    for part in (schema, schema["$defs"]["Wishes"]):
        assert set(part["required"]) == set(part["properties"])
        assert part["additionalProperties"] is False

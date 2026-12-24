import sqlite3

from flask import current_app, g
from pydantic import TypeAdapter

from .models import Course, Section, StudentRecord

_COURSES = TypeAdapter(list[Course])
_SECTIONS = TypeAdapter(list[Section])


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with current_app.open_resource("schema.sql") as f:
        get_db().executescript(f.read().decode("utf-8"))


def _save_upload(kind: str, body: bytes):
    with get_db() as db:
        db.execute(
            "INSERT INTO uploads (kind, body) VALUES (?, ?)",
            (kind, body.decode("utf-8")),
        )


def _load_upload(kind: str) -> str:
    row = (
        get_db()
        .execute(
            "SELECT body FROM uploads WHERE kind = ? ORDER BY id DESC LIMIT 1", (kind,)
        )
        .fetchone()
    )
    return row["body"] if row else "[]"


def save_catalog(courses: list[Course]):
    body = _COURSES.dump_json(courses).decode("utf-8")
    with get_db() as db:
        if body == _load_upload("catalog"):
            return
        db.execute("INSERT INTO uploads (kind,body) VALUES ('catalog',?)", (body,))
        db.execute("INSERT INTO uploads (kind,body) VALUES ('timetable','[]')")
        db.execute("UPDATE records SET body=json_set(body,'$.confirmed',json('false'))")


def load_catalog() -> list[Course]:
    return _COURSES.validate_json(_load_upload("catalog"))


def save_timetable(sections: list[Section]):
    _save_upload("timetable", _SECTIONS.dump_json(sections))


def load_timetable() -> list[Section]:
    return _SECTIONS.validate_json(_load_upload("timetable"))


# These two take no student id on purpose: they only reach the logged-in
# student's own record.


def save_my_record(record: StudentRecord):
    with get_db() as db:
        db.execute(
            "INSERT INTO records (user_id, body) VALUES (?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET body = excluded.body",
            (g.user["id"], record.model_dump_json()),
        )


def load_my_record() -> StudentRecord | None:
    row = (
        get_db()
        .execute("SELECT body FROM records WHERE user_id = ?", (g.user["id"],))
        .fetchone()
    )
    return StudentRecord.model_validate_json(row["body"]) if row else None

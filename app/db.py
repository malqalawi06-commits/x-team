import sqlite3
from uuid import uuid4

from flask import current_app, g
from pydantic import TypeAdapter

from .models import Course, Planning, Section, StudentRecord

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
        schema = f.read().decode("utf-8")
    db = get_db()
    old = db.execute("SELECT sql FROM sqlite_master WHERE name = 'users'").fetchone()
    if old and "'advisor'" not in old["sql"]:
        _allow_advisors(db, schema)
    db.executescript(schema)


def _allow_advisors(db, schema):
    """Databases made before advisors existed refuse that role. SQLite cannot change the
    rule in place, so the table is copied. Every user keeps their id and password."""
    create = schema[:schema.index(";") + 1].replace("EXISTS users", "EXISTS users_new")
    db.executescript(f"""
        PRAGMA foreign_keys = OFF;
        BEGIN;
        {create}
        INSERT INTO users_new (id, number, name, role, password_hash)
            SELECT id, number, name, role, password_hash FROM users;
        DROP TABLE users;
        ALTER TABLE users_new RENAME TO users;
        COMMIT;
        PRAGMA foreign_keys = ON;
    """)


def identity_user(issuer, subject):
    return get_db().execute(
        "SELECT u.* FROM users u JOIN identities i ON u.id = i.user_id "
        "WHERE i.issuer = ? AND i.subject = ?", (issuer, subject)
    ).fetchone()


def provision_student(issuer, subject):
    # Serialize simultaneous first callbacks. Never match on profile or university data.
    with get_db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = identity_user(issuer, subject)
        if existing:
            return existing
        # Legacy schema requires a unique number and password. Neither is a credential.
        row = db.execute("INSERT INTO users(number, name, role, password_hash) "
                         "VALUES (?, 'Student', 'student', '')", ("oidc:" + uuid4().hex,))
        db.execute("INSERT INTO identities(issuer, subject, user_id) VALUES (?, ?, ?)",
                   (issuer, subject, row.lastrowid))
        return identity_user(issuer, subject)


def _load_upload(kind: str) -> str:
    row = get_db().execute(
        "SELECT body FROM uploads WHERE kind = ? ORDER BY id DESC LIMIT 1", (kind,)
    ).fetchone()
    return row["body"] if row else "[]"


def uploaded_at(kind: str) -> str | None:
    row = get_db().execute(
        "SELECT created_at FROM uploads WHERE kind = ? AND body != '[]' ORDER BY id DESC LIMIT 1",
        (kind,),
    ).fetchone()
    return row["created_at"] if row else None


def _forget_choices(db):
    """A chosen schedule is only valid for the files it was built from."""
    db.execute("UPDATE planning SET body = json_set(body, '$.chosen', json('[]'), "
               "'$.finalized', json('false'), '$.recommended', json('null'))")


def save_catalog(courses: list[Course]):
    """A new catalog also needs a new timetable, and students confirm their record again."""
    body = _COURSES.dump_json(courses).decode("utf-8")
    with get_db() as db:
        if body == _load_upload("catalog"):
            return
        db.execute("INSERT INTO uploads (kind, body) VALUES ('catalog', ?)", (body,))
        db.execute("INSERT INTO uploads (kind, body) VALUES ('timetable', '[]')")
        db.execute("UPDATE records SET body = json_set(body, '$.confirmed', json('false'))")
        _forget_choices(db)


def load_catalog() -> list[Course]:
    return _COURSES.validate_json(_load_upload("catalog"))


def save_timetable(sections: list[Section]):
    body = _SECTIONS.dump_json(sections).decode("utf-8")
    with get_db() as db:
        if body == _load_upload("timetable"):
            return
        db.execute("INSERT INTO uploads (kind, body) VALUES ('timetable', ?)", (body,))
        _forget_choices(db)


def load_timetable() -> list[Section]:
    return _SECTIONS.validate_json(_load_upload("timetable"))


# --- The logged-in student's own rows ---
# None of these takes a student id, on purpose: they cannot reach anyone else's data.

def _save_mine(table: str, body: str):
    with get_db() as db:
        db.execute(
            f"INSERT INTO {table} (user_id, body) VALUES (?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET body = excluded.body",
            (g.user["id"], body),
        )


def _load_mine(table: str) -> str | None:
    row = get_db().execute(
        f"SELECT body FROM {table} WHERE user_id = ?", (g.user["id"],)
    ).fetchone()
    return row["body"] if row else None


def save_my_record(record: StudentRecord):
    _save_mine("records", record.model_dump_json())


def load_my_record() -> StudentRecord | None:
    body = _load_mine("records")
    return StudentRecord.model_validate_json(body) if body else None


def save_my_planning(planning: Planning):
    _save_mine("planning", planning.model_dump_json())


def load_my_planning() -> Planning:
    body = _load_mine("planning")
    return Planning.model_validate_json(body) if body else Planning()


def delete_my_data():
    with get_db() as db:
        for table in ("records", "planning", "advisor_requests"):
            db.execute(f"DELETE FROM {table} WHERE user_id = ?", (g.user["id"],))


def my_requests() -> list[dict]:
    """What I sent to the advisors, newest first."""
    return _requests("WHERE user_id = ? ORDER BY id DESC", (g.user["id"],))


def send_request(major: str, sections: list[Section], note: str) -> bool:
    """False if one of my requests is still waiting for a reply."""
    try:
        with get_db() as db:
            db.execute("INSERT INTO advisor_requests (user_id, major, sections, note) "
                       "VALUES (?, ?, ?, ?)",
                       (g.user["id"], major, _SECTIONS.dump_json(sections).decode(), note))
    except sqlite3.IntegrityError:
        return False
    return True


def withdraw_request():
    with get_db() as db:
        db.execute("DELETE FROM advisor_requests WHERE user_id = ? AND reply IS NULL",
                   (g.user["id"],))


# --- For advisors ---

def open_requests() -> list[dict]:
    """Requests nobody has answered, oldest first. Never says who sent them."""
    return _requests("WHERE reply IS NULL ORDER BY id", ())


def answer_request(request_id: int, reply: str) -> bool:
    """False if another advisor was first, or the student withdrew it."""
    with get_db() as db:
        done = db.execute(
            "UPDATE advisor_requests SET reply = ?, replied_at = CURRENT_TIMESTAMP, "
            "advisor_id = ? WHERE id = ? AND reply IS NULL",
            (reply, g.user["id"], request_id))
    return done.rowcount == 1


def _requests(where: str, values: tuple) -> list[dict]:
    # user_id and advisor_id are left out, so no page can show them by accident.
    rows = get_db().execute(
        f"SELECT id, major, sections, note, created_at, reply, replied_at "
        f"FROM advisor_requests {where}", values).fetchall()
    return [{**row, "sections": _SECTIONS.validate_json(row["sections"])} for row in rows]

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    number TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('student', 'admin', 'advisor')),
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS identities (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
    PRIMARY KEY (issuer, subject)
);

-- One row per uploaded file. The newest of each kind is the current one.
-- body is a JSON list of Course or Section (see models.py).
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('catalog', 'timetable')),
    body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- body is a JSON Planning: the request, the chosen schedule and its confirmation.
CREATE TABLE IF NOT EXISTS planning (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    body TEXT NOT NULL
);

-- body is a JSON StudentRecord.
CREATE TABLE IF NOT EXISTS records (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    body TEXT NOT NULL
);

-- What a student sends to the advisors. Advisors only ever see major, sections (a JSON
-- list of Section, as it was when sent) and note. The first reply closes the request.
CREATE TABLE IF NOT EXISTS advisor_requests (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    major TEXT NOT NULL,
    sections TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reply TEXT,
    replied_at TEXT,
    advisor_id INTEGER REFERENCES users(id)
);
-- A student has at most one request waiting.
CREATE UNIQUE INDEX IF NOT EXISTS one_open_request
    ON advisor_requests (user_id) WHERE reply IS NULL;

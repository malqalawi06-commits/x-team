import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask

from . import db
from .routes import admin, advisor, auth, pages, planning, record


def _secret_key(folder: Path) -> str:
    """Made on first run and kept out of Git, so nobody has to set one."""
    path = folder / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text()


def create_app(config: dict | None = None) -> Flask:
    load_dotenv(override=True)  # .env wins over an old key saved in Windows
    app = Flask(__name__, instance_relative_config=True)
    folder = Path(app.instance_path)
    app.config.update(
        DATABASE=str(folder / "app.db"),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        SESSION_COOKIE_SAMESITE="Lax",
        GROQ_API_KEY=os.getenv("GROQ_API_KEY", ""),
        GROQ_TEXT_MODEL=os.getenv("GROQ_TEXT_MODEL", "openai/gpt-oss-120b"),
    )
    app.config.update(config or {})
    if not app.config.get("SECRET_KEY"):
        folder.mkdir(exist_ok=True)
        app.config["SECRET_KEY"] = _secret_key(folder)

    app.teardown_appcontext(db.close_db)
    with app.app_context():
        db.init_db()

    # pages comes first: it sets the language before anything else runs.
    for part in (pages, auth, admin, record, planning, advisor):
        app.register_blueprint(part.bp)
    return app

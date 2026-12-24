from functools import wraps

import click
from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import get_db

bp = Blueprint("auth", __name__, cli_group=None)


@bp.before_app_request
def load_user():
    g.user = None
    if "user_id" in session:
        g.user = (
            get_db()
            .execute("SELECT * FROM users WHERE id = ?", (session["user_id"],))
            .fetchone()
        )


def role_required(role: str):
    """Server-side check: logged in, and with this role."""

    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login"))
            if g.user["role"] != role:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorate


@bp.get("/")
def index():
    if g.user is None:
        return redirect(url_for("auth.login"))
    return redirect(
        url_for("admin.data" if g.user["role"] == "admin" else "student.plan")
    )


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = (
            get_db()
            .execute(
                "SELECT * FROM users WHERE number = ?",
                (request.form.get("number", ""),),
            )
            .fetchone()
        )
        if user and check_password_hash(
            user["password_hash"], request.form.get("password", "")
        ):
            session.clear()
            session["user_id"] = user["id"]
            return redirect(url_for("auth.index"))
        flash("الرقم أو كلمة المرور غير صحيحة")
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.cli.command("add-user")
@click.argument("number")
@click.argument("name")
@click.option("--role", type=click.Choice(["student", "admin"]), default="student")
@click.password_option()
def add_user(number, name, role, password):
    """Add a user, or replace the name, role and password of an existing one."""
    with get_db() as db:
        db.execute(
            "INSERT INTO users (number, name, role, password_hash) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (number) DO UPDATE SET name = excluded.name, "
            "role = excluded.role, password_hash = excluded.password_hash",
            (number, name, role, generate_password_hash(password)),
        )
    click.echo(f"Saved {role} {number}")


@bp.after_app_request
def private_responses(response):
    if g.get("user"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.app_errorhandler(413)
def too_large(error):
    return "حجم الملف يتجاوز 10 ميغابايت", 413

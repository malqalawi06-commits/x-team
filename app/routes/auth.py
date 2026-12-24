import re
from functools import wraps

import click
from flask import (Blueprint, abort, flash, g, redirect, render_template, request, session,
                   url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from ..ai.privacy import normalise
from ..db import get_db
from ..i18n import tr

bp = Blueprint("auth", __name__, cli_group=None)


@bp.before_app_request
def load_user():
    g.user = None
    if "user_id" in session:
        g.user = get_db().execute(
            "SELECT * FROM users WHERE id = ?", (session["user_id"],)
        ).fetchone()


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


def _enter(user):
    """Start a clean session, but keep the language."""
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    session["user_id"] = user["id"]
    return redirect(url_for("pages.start"))


def _find(number: str):
    return get_db().execute("SELECT * FROM users WHERE number = ?", (number,)).fetchone()


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        number = normalise(request.form.get("number", "")).strip()
        user = _find(number)
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            return _enter(user)
        flash(tr("الرقم أو كلمة المرور غير صحيحة", "The number or password is not correct"))
        return render_template("login.html", number=number)
    return redirect(url_for("pages.start")) if g.user else render_template("login.html", number="")


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        number = normalise(request.form.get("number", "")).strip()
        name = " ".join(request.form.get("name", "").split())
        password = request.form.get("password", "")
        problem = None
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-]{2,19}", number):
            problem = tr("اكتب رقمك الجامعي كما هو مطبوع على خطتك",
                         "Write your university number as printed on your plan")
        elif not 2 <= len(name) <= 80:
            problem = tr("اكتب اسمك الكامل", "Write your full name")
        elif len(password) < 8:
            problem = tr("كلمة المرور 8 أحرف على الأقل",
                         "The password needs at least 8 characters")
        elif password != request.form.get("again", ""):
            problem = tr("كلمتا المرور غير متطابقتين", "The two passwords are different")
        elif _find(number):
            problem = tr("يوجد حساب بهذا الرقم. سجّل الدخول، أو راجع دائرة التسجيل",
                         "This number already has an account. Log in, or contact the "
                         "registration office")
        if problem:
            flash(problem)
            return render_template("signup.html", number=number, name=name)
        with get_db() as db:
            # Always a student: administrators and advisors are added by the command below.
            db.execute("INSERT INTO users (number, name, role, password_hash) "
                       "VALUES (?, ?, 'student', ?)",
                       (number, name, generate_password_hash(password)))
        return _enter(_find(number))
    return render_template("signup.html", number="", name="")


@bp.post("/logout")
def logout():
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    return redirect(url_for("pages.home"))


@bp.cli.command("add-user")
@click.argument("number")
@click.argument("name")
@click.option("--role", type=click.Choice(["student", "advisor", "admin"]), default="student")
@click.password_option()
def add_user(number, name, role, password):
    """Add a user, or replace the name, role and password of an existing one."""
    with get_db() as db:
        db.execute(
            "INSERT INTO users (number, name, role, password_hash) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (number) DO UPDATE SET name = excluded.name, role = excluded.role, "
            "password_hash = excluded.password_hash",
            (normalise(number).strip(), name, role, generate_password_hash(password)),
        )
    click.echo(f"Saved {role} {number}")


@bp.after_app_request
def private_responses(response):
    if g.get("user"):
        response.headers["Cache-Control"] = "private, no-store"
    return response

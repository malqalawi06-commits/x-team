import re
import secrets
import sqlite3
from functools import wraps
from urllib.parse import urlencode, urlsplit

import click
import requests
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.flask_client import OAuth
from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, session, url_for)
from joserfc.errors import JoseError
from werkzeug.security import check_password_hash, generate_password_hash

from ..ai.privacy import normalise
from ..db import get_db, identity_user, provision_student
from ..i18n import tr

bp = Blueprint("auth", __name__, cli_group=None)


def configure(app):
    cfg = app.config
    development = app.testing or cfg["APP_ENV"] == "development"
    cfg["SESSION_COOKIE_SECURE"] = not development
    if cfg["AUTH_MODE"] == "local" and development:
        return
    if cfg["AUTH_MODE"] != "auth0":
        raise ValueError("Local login requires development or testing")
    domain = cfg["AUTH0_DOMAIN"]
    base = cfg["APP_BASE_URL"]
    if not all((domain, base, cfg["AUTH0_CLIENT_ID"], cfg["AUTH0_CLIENT_SECRET"])):
        return  # Show setup instructions without enabling password login.
    origin = urlsplit(base)
    loopback = development and origin.hostname in ("localhost", "127.0.0.1")
    if not (re.fullmatch(r"[A-Za-z0-9.-]+", domain) and origin.hostname
            and not (origin.username or origin.password or origin.path or origin.query or origin.fragment)
            and (origin.scheme == "https" or (loopback and origin.scheme == "http"))):
        raise ValueError("Check AUTH0_DOMAIN and APP_BASE_URL")
    cfg["ISSUER"] = f"https://{domain}/"
    app.extensions["auth0"] = make_client(app)


def make_client(app):
    return OAuth(app).register(
        "auth0", client_id=app.config["AUTH0_CLIENT_ID"],
        client_secret=app.config["AUTH0_CLIENT_SECRET"],
        server_metadata_url=app.config["ISSUER"] + ".well-known/openid-configuration",
        client_kwargs={"scope": "openid email", "code_challenge_method": "S256",
                       "token_endpoint_auth_method": "client_secret_post"},
    )


def local():
    return current_app.config["AUTH_MODE"] == "local"


@bp.before_app_request
def load_user():
    g.user = None
    if not local():
        issuer = current_app.config.get("ISSUER")
        if (issuer and session.get("issuer") == issuer and session.get("subject")
                and session.get("email_verified") is True):
            user = identity_user(issuer, session["subject"])
            if user and user["id"] == session.get("user_id"):
                g.user = user
        return
    if "user_id" in session and session.get("local") is True:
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


def _enter(user, **identity):
    """Start a clean session, but keep the language."""
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    session["user_id"] = user["id"]
    session.update(identity, local=local())
    return redirect(url_for("pages.start"))


def _find(number: str):
    return get_db().execute("SELECT * FROM users WHERE number = ?", (number,)).fetchone()


@bp.route("/login", methods=["GET", "POST"])
def login():
    if not local():
        if request.method != "GET":
            abort(405)
        if g.user:
            return redirect(url_for("pages.start"))
        return render_template("login.html", ready="auth0" in current_app.extensions)

    if request.method == "POST":
        number = normalise(request.form.get("number", "")).strip()
        user = _find(number)
        if user and user["password_hash"] and check_password_hash(user["password_hash"], request.form.get("password", "")):
            return _enter(user)
        flash(tr("الرقم أو كلمة المرور غير صحيحة", "The number or password is not correct"))
        return render_template("login.html", number=number)
    return redirect(url_for("pages.start")) if g.user else render_template("login.html", number="")


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if not local():
        if request.method != "GET":
            abort(405)
        return _authorize(screen_hint="signup", prompt="login")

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


def _failure(message, status):
    flash(message)
    return render_template("login.html", ready="auth0" in current_app.extensions), status


def _authorize(**options):
    client = current_app.extensions.get("auth0")
    if not client:
        return redirect(url_for("auth.login"))
    try:
        return client.authorize_redirect(
            current_app.config["APP_BASE_URL"] + "/callback", **options)
    except (OAuthError, requests.RequestException, ValueError):
        # Do not expose provider responses, codes or tokens to the browser.
        return _failure(tr("تعذر الاتصال بخدمة الدخول.", "Login service unavailable."), 503)


@bp.get("/authorize")
def authorize():
    return _authorize(prompt="login")


@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    cfg = current_app.config
    if "auth0" not in current_app.extensions:
        return redirect(url_for("auth.login"))
    if request.method == "GET":
        session["reset_nonce"] = secrets.token_hex(24)
        return render_template("reset.html", nonce=session["reset_nonce"])
    nonce = session.pop("reset_nonce", None)
    if not nonce or not secrets.compare_digest(nonce.encode(), request.form.get("nonce", "").encode()):
        abort(400)
    email = request.form.get("email", "").strip()
    if email and len(email) <= 254:
        try:
            requests.post(cfg["ISSUER"] + "dbconnections/change_password",
                          json={"client_id": cfg["AUTH0_CLIENT_ID"], "email": email,
                                "connection": cfg["AUTH0_CONNECTION"]},
                          timeout=8, allow_redirects=False)
        except requests.RequestException:
            current_app.logger.warning("Password reset service unavailable")
    flash(tr("إذا كان البريد مسجّلًا، فستصلك تعليمات إعادة تعيين كلمة المرور.",
             "If the address is registered, you will receive reset instructions."))
    return redirect(url_for("auth.login"))


@bp.get("/callback")
def callback():
    client = current_app.extensions.get("auth0")
    if not client:
        abort(404)
    lang = session.get("lang")
    try:
        # Authlib checks state and validates the ID token and nonce for openid.
        token = client.authorize_access_token()
    except (OAuthError, JoseError, requests.RequestException, ValueError):
        return _failure(tr("تعذر تسجيل الدخول. حاول مجددًا.", "Sign-in failed. Try again."), 400)
    finally:
        session.clear()
        g.user = None
        if lang:
            session["lang"] = lang
    claims = token.get("userinfo") or {}
    issuer = current_app.config["ISSUER"]
    sub = claims.get("sub")
    if (not token.get("id_token") or claims.get("iss") != issuer
            or not isinstance(sub, str) or not sub.strip()):
        abort(403)
    if claims.get("email_verified") is not True:
        return _failure(tr("افتح رابط تأكيد بريدك الإلكتروني ثم سجّل الدخول مجددًا.",
                           "Verify your email using the link, then sign in again."), 403)
    return _enter(provision_student(issuer, sub), issuer=issuer, subject=sub,
                  email_verified=True)


@bp.post("/logout")
def logout():
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang
    cfg = current_app.config
    if not local() and cfg.get("ISSUER"):
        query = urlencode({"client_id": cfg["AUTH0_CLIENT_ID"],
                           "returnTo": cfg["APP_BASE_URL"] + "/"})
        return redirect(cfg["ISSUER"] + "v2/logout?" + query)
    return redirect(url_for("pages.home"))


@bp.cli.command("add-user")
@click.argument("number")
@click.argument("name")
@click.option("--role", type=click.Choice(["student", "advisor", "admin"]), default="student")
@click.password_option()
def add_user(number, name, role, password):
    """Add a user, or replace the name, role and password of an existing one."""
    if not local():
        raise click.ClickException("Password accounts are for local development only")
    with get_db() as db:
        db.execute(
            "INSERT INTO users (number, name, role, password_hash) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (number) DO UPDATE SET name = excluded.name, role = excluded.role, "
            "password_hash = excluded.password_hash",
            (normalise(number).strip(), name, role, generate_password_hash(password)),
        )
    click.echo(f"Saved {role} {number}")


@bp.cli.command("bind-identity")
@click.argument("subject")
@click.argument("number")
def bind_identity(subject, number):
    """Administrator only. Bind a verified external identity to an existing user."""
    issuer = current_app.config.get("ISSUER")
    user = _find(number)
    if not issuer or not subject.strip() or not user:
        raise click.ClickException("Check Auth0 configuration, subject and local number")
    try:
        with get_db() as db:
            db.execute("INSERT INTO identities VALUES (?, ?, ?)", (issuer, subject, user["id"]))
    except sqlite3.IntegrityError:
        raise click.ClickException("Identity or user already linked") from None


@bp.cli.command("set-role")
@click.argument("subject")
@click.argument("role", type=click.Choice(["student", "advisor", "admin"]))
def set_role(subject, role):
    """Administrator only. Change the role of an already linked identity."""
    user = identity_user(current_app.config.get("ISSUER"), subject)
    if not user:
        raise click.ClickException("Unknown identity")
    with get_db() as db:
        db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user["id"]))


@bp.after_app_request
def private_responses(response):
    if g.get("user") or request.blueprint == "auth":
        response.headers["Cache-Control"] = "private, no-store"
    return response

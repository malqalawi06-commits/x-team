"""Pages outside the six steps: home, language, the guide and errors."""
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from groq import GroqError
from pydantic import ValidationError

from .. import i18n
from ..ai.guide import search_guide
from ..i18n import clock, day_name, hours_text, label, tr
from .auth import role_required
from .journey import next_step, steps

bp = Blueprint("pages", __name__)


@bp.before_app_request
def choose_language():
    lang = session.get("lang") or request.accept_languages.best_match(["ar", "en"], "ar")
    i18n.language.set("en" if lang == "en" else "ar")


@bp.record_once
def template_helpers(state):
    # Globals, not context values, so that imported macros can use them too.
    state.app.jinja_env.globals.update(
        tr=tr, label=label, day_name=day_name, clock=clock, journey=steps, hours_text=hours_text)


@bp.app_context_processor
def current_language():
    return {"lang": i18n.language.get()}


@bp.post("/language/<lang>")
def language(lang):
    session["lang"] = "en" if lang == "en" else "ar"
    target = request.form.get("next", "/")
    # Only a path on this site, never another address.
    safe = target.startswith("/") and not target.startswith(("//", "/\\"))
    return redirect(target if safe else "/")


@bp.get("/")
def home():
    return render_template("home.html")


@bp.get("/start")
def start():
    """The main button: always leads to the right next step."""
    if g.user is None:
        return redirect(url_for("auth.signup"))
    homes = {"admin": "admin.data", "advisor": "advisor.inbox"}
    return redirect(url_for(homes.get(g.user["role"]) or next_step()))


@bp.route("/guide", methods=["GET", "POST"])
@role_required("student")
def guide():
    question = request.form.get("question", "").strip()[:500]
    sources = None
    if question:
        try:
            sources = search_guide(question)  # hides the name and number before sending
        except (GroqError, RuntimeError, ValidationError):
            flash(tr("البحث غير متاح الآن. جرّب بعد قليل.",
                     "Search is not available right now. Try again shortly."))
    return render_template("guide.html", question=question, sources=sources)


@bp.app_errorhandler(403)
@bp.app_errorhandler(404)
@bp.app_errorhandler(405)
@bp.app_errorhandler(413)
@bp.app_errorhandler(500)
def failed(error):
    code = getattr(error, "code", 500)
    messages = {
        403: tr("هذه الصفحة ليست متاحة لحسابك", "Your account cannot open this page"),
        413: tr("حجم الملف يتجاوز 10 ميغابايت", "The file is larger than 10 MB"),
        500: tr("حدث خطأ غير متوقع. بياناتك محفوظة، جرّب مرة أخرى",
                "Something went wrong. Your data is saved, so try again"),
    }
    text = messages.get(code, tr("الصفحة غير موجودة", "This page does not exist"))
    return render_template("error.html", message=text), code

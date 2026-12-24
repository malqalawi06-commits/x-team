"""Questions from students to human advisors at the same university.

An advisor sees the major, the schedule and the note. Nothing on these pages, or in the
data they are given, says who the student is.
"""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import db
from ..ai.privacy import HIDDEN, redact
from ..i18n import tr
from ..rules.checker import check_schedule
from .auth import role_required
from .journey import confirmed_record
from .planning import chosen_sections, week

bp = Blueprint("advisor", __name__, url_prefix="/advisor")
MASK = "•••"  # what the advisor sees in place of a name or number


def _clean(field: str, limit: int) -> str:
    """The student's words without their own name and number."""
    text = " ".join(request.form.get(field, "").split())[:limit]
    hidden = redact(text, g.user["name"], g.user["number"])
    return hidden.replace(HIDDEN, MASK) if HIDDEN in hidden else text


@bp.route("", methods=["GET", "POST"])
@role_required("student")
def ask():
    record = confirmed_record()
    sections = chosen_sections() if record else []
    if sections and check_schedule(sections, record, db.load_catalog(), db.load_timetable(),
                                   allow_graduation_exception=False):
        sections = []
    if request.method == "POST":
        major, note = _clean("major", 60), _clean("note", 1000)
        if not sections:
            flash(tr("اعتمد جدولًا أولًا", "Adopt a schedule first"))
        elif not major or not note:
            flash(tr("اكتب تخصصك وملاحظتك", "Write your major and your note"))
        elif not db.send_request(major, sections, note):
            flash(tr("لديك سؤال ينتظر الرد. اسحبه إذا أردت إرسال غيره",
                     "You already have a question waiting. Withdraw it to send another"))
        else:
            flash(tr("أُرسل سؤالك إلى المرشدين", "Your question was sent to the advisors"),
                  "success")
            if MASK in major + note:
                flash(tr("أخفينا اسمك أو رقمك الجامعي من النص قبل إرساله",
                         "We hid your name or university number from the text before sending"))
        return redirect(url_for("advisor.ask"))
    mine = db.my_requests()
    return render_template(
        "ask.html", sections=sections, week=week, major=record.major if record else "",
        waiting=next((r for r in mine if r["reply"] is None), None),
        answered=[r for r in mine if r["reply"] is not None])


@bp.post("/withdraw")
@role_required("student")
def withdraw():
    db.withdraw_request()
    flash(tr("سُحب سؤالك", "Your question was withdrawn"), "success")
    return redirect(url_for("advisor.ask"))


@bp.get("/inbox")
@role_required("advisor")
def inbox():
    return render_template("inbox.html", requests=db.open_requests(), week=week)


@bp.post("/inbox/<int:request_id>")
@role_required("advisor")
def answer(request_id):
    reply = request.form.get("reply", "").strip()[:2000]
    if not reply:
        flash(tr("اكتب الرد أولًا", "Write a reply first"))
    elif db.answer_request(request_id, reply):
        flash(tr("أُرسل ردك إلى الطالب، وأُزيل الطلب من القائمة",
                 "Your reply was sent, and the request left the list"), "success")
    else:
        flash(tr("هذا الطلب لم يعد مفتوحًا. رد عليه مرشد آخر أو سحبه الطالب",
                 "This request is closed. Another advisor answered it, or the student "
                 "withdrew it"))
    return redirect(url_for("advisor.inbox"))

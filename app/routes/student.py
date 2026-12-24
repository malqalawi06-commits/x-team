from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import db
from ..ai.understand import understand_request
from ..files.plan import read_plan
from ..files.tables import BadFile
from ..rules.checker import check_eligibility
from ..rules.scheduler import build_schedules
from ..rules.totals import calculate_totals
from .auth import role_required

bp = Blueprint("student", __name__)


def confirmed_record():
    record = db.load_my_record()
    return record if record and record.confirmed else None


def ask_for_plan():
    flash("ارفع خطتك الدراسية وأكدها أولا")
    return redirect(url_for("student.plan"))


@bp.route("/plan", methods=["GET", "POST"])
@role_required("student")
def plan():
    """Journey 2: upload the plan, then check what was read."""
    if request.method == "POST":
        file = request.files.get("plan")
        try:
            if not file or not file.filename:
                raise BadFile("اختر ملفا أولا")
            record = read_plan(file.read(), file.filename, db.load_catalog())
            record = calculate_totals(record)
            record.confirmed = False
            db.save_my_record(record)
        except BadFile as error:
            flash(str(error))
        return redirect(url_for("student.plan"))
    return render_template("plan.html", record=db.load_my_record())


@bp.post("/plan/confirm")
@role_required("student")
def confirm_plan():
    record = db.load_my_record()
    if record is None:
        return ask_for_plan()
    if any(question.answer is None for question in record.questions):
        flash("أجب عن كل الأسئلة قبل التأكيد")
    else:
        record.confirmed = True
        db.save_my_record(record)
    return redirect(url_for("student.plan"))


@bp.get("/courses")
@role_required("student")
def courses():
    """Journey 3: what can I take?"""
    record = confirmed_record()
    if record is None:
        return ask_for_plan()
    results = check_eligibility(record, db.load_catalog(), db.load_timetable())
    return render_template("courses.html", results=results)


@bp.route("/schedule", methods=["GET", "POST"])
@role_required("student")
def schedule():
    """Journey 4: understand the request, then suggest up to 3 schedules."""
    record = confirmed_record()
    if record is None:
        return ask_for_plan()
    text = request.form.get("text", "").strip()
    understood = result = None
    if text:
        understood = understand_request(text)
        result = build_schedules(understood, record, db.load_catalog(), db.load_timetable())
    return render_template("schedule.html", text=text, understood=understood, result=result)

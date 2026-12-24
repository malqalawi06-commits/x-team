from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from groq import GroqError
from pydantic import ValidationError

from .. import db
from ..ai.guide import get_article, search_guide
from ..ai.privacy import normalise, redact
from ..ai.understand import understand_request
from ..files.plan import GRADES as PLAN_GRADES
from ..files.plan import apply_answers, read_plan
from ..files.tables import BadFile
from ..models import CourseStatus, Question, StudentRecord, TakenCourse
from ..rules.checker import check_eligibility
from ..rules.scheduler import build_schedules
from ..rules.totals import calculate_totals
from . import offline
from .auth import role_required

bp = Blueprint("student", __name__)
GRADES = [*PLAN_GRADES, "تدرس", "معفى"]
REVIEW = "راجعت الفرق وأقبل الحساب المعروض"
RETRY = "تعذّر الاتصال بالخدمة. جرب كمان شوي."


def load_review(catalog):
    """Recheck saved totals when the backend becomes available or its rules change."""
    record = db.load_my_record()
    if not record:
        return None, []
    confirmed = record.confirmed
    previous = (record.gpa, record.completed_hours, record.on_probation)
    record, issues = reconcile(record, catalog)
    current = (record.gpa, record.completed_hours, record.on_probation)
    record.confirmed = (
        confirmed
        and previous == current
        and not issues
        and all(q.answer for q in record.questions)
    )
    return record, issues


def confirmed_record():
    record, _ = load_review(db.load_catalog())
    return record if record and record.confirmed else None


def ask_for_plan():
    flash("ارفع خطتك الدراسية وأكدها أولا")
    return redirect(url_for("student.plan"))


def reconcile(record, catalog):
    record.confirmed = False
    try:
        record = calculate_totals(record)
    except NotImplementedError:
        # main ships the interface before the rules engine. Never invent a total.
        g.totals_pending = True
        record.gpa = None
        record.completed_hours = 0
        record.on_probation = False
    codes = {c.code: c for c in catalog}
    issues = []
    checked = [c for c in record.courses if c.status != CourseStatus.EXEMPT]
    unknown = sum(c.code not in codes for c in checked)
    wrong_catalog = bool(catalog) and unknown >= 5 and unknown * 2 > len(checked)
    if wrong_catalog:
        issues.append(
            f"{unknown} من {len(checked)} رموز في الخطة غير موجودة في فهرس المواد المرفوع. "
            "غالبًا الفهرس لخطة أخرى. اطلب من المسؤول رفع الفهرس الخاص بهذه الخطة."
        )
    for i, c in enumerate(record.courses, 1):
        if c.status == CourseStatus.UNCLEAR or (
            c.status == CourseStatus.COMPLETED and c.grade not in GRADES
        ):
            issues.append(f"حدّد التقدير في الصف {i}")
        if catalog and c.code not in codes and c.status != CourseStatus.EXEMPT:
            if not wrong_catalog:
                issues.append(f"رمز غير مطابق للفهرس في الصف {i}")
        elif c.code in codes and c.credits != codes[c.code].credits:
            issues.append(f"تحقق من ساعات الصف {i} وحدّثه من الفهرس")
    flags = {}
    if any(
        c.code not in codes and c.status == CourseStatus.EXEMPT for c in record.courses
    ):
        flags["exempt"] = (
            "توجد إعفاءات خارج الفهرس. تأكد منها، فهي للساعات فقط ولا تُطرح للتسجيل."
        )
    old = {q.id: q for q in record.questions}
    record.questions = [q for q in record.questions if not q.id.startswith("review:")]
    for key, text in flags.items():
        ident = "review:" + key
        prev = old.get(ident)
        record.questions.append(
            prev
            if prev and prev.text == text
            else Question(id=ident, text=text, options=[REVIEW])
        )
    return record, issues


def apply_edits(record, catalog):
    lookup = {c.code: c for c in catalog}
    answers = {
        q.id: request.form.get(f"answer{i}", "").strip()[:300]
        for i, q in enumerate(record.questions)
    }
    # Resolve the reader's questions against the original row numbers before deletions.
    try:
        updated = apply_answers(record, answers, catalog)
    except KeyError as exc:
        raise BadFile("تغير فهرس المواد. أعد رفع الخطة.") from exc
    pending = {}
    retained = []
    for q in updated.questions:
        if q.id.startswith("row:"):
            _, index, field = q.id.split(":")
            pending.setdefault(int(index), []).append((field, q))
        else:
            retained.append(q)
    revised = []
    for i, c in enumerate(updated.courses + [None]):
        if request.form.get(f"drop{i}"):
            continue
        if i in pending:
            # Unchanged HTML inputs must not overwrite a correction from the reader.
            if c.status == CourseStatus.UNCLEAR:
                for field, question in pending[i]:
                    question.id = f"row:{len(revised)}:{field}"
                    retained.append(question)
            revised.append(c)
            continue
        code = normalise(request.form.get(f"code{i}", "")).strip()
        grade = request.form.get(f"grade{i}", "")
        if not code and not grade:
            if c:
                revised.append(c)
            continue
        if c and not code:
            code = c.code
        if c and code == c.code and grade == grade_label(c) and code not in lookup:
            revised.append(c)
            continue
        if code not in lookup or grade not in GRADES:
            raise BadFile(f"اختر رمزًا وتقديرًا صحيحين للصف {i + 1}")
        subject = lookup[code]
        status = {"تدرس": "in_progress", "معفى": "exempt"}.get(grade, "completed")
        revised.append(
            TakenCourse(
                code=code,
                name=subject.name,
                credits=subject.credits,
                grade=grade if status == "completed" else None,
                status=status,
                term=c.term if c else None,
            )
        )
    record.courses = revised
    record.questions = retained
    return reconcile(record, catalog)


def grade_label(c):
    return {"exempt": "معفى", "in_progress": "تدرس"}.get(c.status, c.grade or "")


@bp.route("/plan", methods=["GET", "POST"])
@role_required("student")
def plan():
    catalog = db.load_catalog()
    if request.method == "POST":
        file = request.files.get("plan")
        try:
            if not catalog:
                raise BadFile("يجب رفع فهرس المواد أولًا")
            if not file:
                raise BadFile("اختر ملفًا أولا")
            data = file.read()
            try:
                record = read_plan(data, file.filename, catalog)
            except NotImplementedError:
                if data.startswith(b"%PDF"):
                    data = offline.render_scan(data)
                record = offline.pdf_record(data, catalog)
            except BadFile as error:
                # Only the two-column report has this local adapter.
                record = offline.read_report(data, catalog, error)
            record, _ = reconcile(record, catalog)
            db.save_my_record(record)
        except BadFile as error:
            flash(str(error))
        except (GroqError, RuntimeError, ValidationError):
            flash(RETRY)
        return redirect(url_for("student.plan"))
    record, issues = load_review(catalog)
    return render_template(
        "plan.html",
        record=record,
        catalog=catalog,
        grades=GRADES,
        repeat=get_article(12),
        label=grade_label,
        pending_rows={
            int(q.id.split(":")[1]) for q in record.questions if q.id.startswith("row:")
        }
        if record
        else set(),
        issues=issues,
        ready=bool(
            record
            and record.courses
            and not issues
            and all(q.answer for q in record.questions)
        ),
    )


@bp.post("/plan/edit")
@role_required("student")
def edit_plan():
    catalog = db.load_catalog()
    record = db.load_my_record() or StudentRecord(courses=[])
    try:
        if record.confirmed:
            record, _ = reconcile(record, catalog)
        record, _ = apply_edits(record, catalog)
        db.save_my_record(record)
        flash("تم حفظ تعديلات الخطة")
    except BadFile as exc:
        flash(str(exc))
    return redirect(url_for("student.plan"))


@bp.post("/plan/delete")
@role_required("student")
def delete_plan():
    with db.get_db() as conn:
        conn.execute("DELETE FROM records WHERE user_id=?", (g.user["id"],))
    flash("حُذفت خطتك من حسابك")
    return redirect(url_for("student.plan"))


@bp.post("/plan/confirm")
@role_required("student")
def confirm_plan():
    record = db.load_my_record()
    if not record or not record.courses:
        return ask_for_plan()
    record, issues = reconcile(record, db.load_catalog())
    if issues or not all(q.answer for q in record.questions):
        flash("صحح الصفوف وأجب عن كل الأسئلة قبل التأكيد")
    else:
        record.confirmed = True
        db.save_my_record(record)
    return redirect(url_for("student.plan"))


@bp.get("/courses")
@role_required("student")
def courses():
    record = confirmed_record()
    if not record:
        return ask_for_plan()
    catalog = db.load_catalog()
    table = db.load_timetable()
    try:
        options = check_eligibility(record, catalog, table)
    except NotImplementedError:
        return render_template(
            "not_built.html", part="التحقق من أهلية المواد غير متاح حاليًا"
        ), 501
    focus = request.args.get("focus")
    if focus not in {item.course_code for item in options if item.allowed}:
        focus = None
    unlocked = [c for c in catalog if focus in c.prerequisites] if focus else []
    return render_template(
        "courses.html",
        results=options,
        repeat=get_article(12),
        focus=focus,
        unlocked=unlocked,
        names={c.code: c.name for c in catalog},
    )


@bp.route("/schedule", methods=["GET", "POST"])
@role_required("student")
def schedule():
    record = confirmed_record()
    if not record:
        return ask_for_plan()
    text = request.form.get("text", "").strip()[:1000]
    understood = result = None
    if text:
        catalog = db.load_catalog()
        try:
            if current_app.config["GROQ_API_KEY"]:
                understood = understand_request(
                    redact(text, g.user["name"], g.user["number"])
                )
            else:
                understood = offline.parse(text, catalog)
            result = build_schedules(
                understood,
                record,
                catalog,
                db.load_timetable(),
            )
            for plan in result.schedules:
                plan.sources = basic_sources(plan.sources)
        except NotImplementedError:
            flash("خدمة اقتراح الجداول غير متاحة حتى يكتمل ربط قواعد التسجيل.")
        except (GroqError, RuntimeError, ValidationError):
            flash(RETRY)
    return render_template(
        "schedule.html",
        text=text,
        understood=understood,
        result=result,
        days=offline.DAYS,
        clock=lambda t: f"{t // 60:02}:{t % 60:02}",
    )


def basic_sources(sources):
    """Keep exact competition quotes, omitting the special load exception."""
    minimum = get_article(3, containing="الفصل الرئيسي")
    visible = []
    for source in sources:
        if source.article == 3:
            if minimum.quote in source.quote:
                visible.append(minimum)
        else:
            visible.append(source)
    return visible


@bp.route("/guide", methods=["GET", "POST"])
@role_required("student")
def guide():
    question = request.form.get("question", "").strip()[:500]
    sources = None
    if question:
        try:
            sources = search_guide(redact(question, g.user["name"], g.user["number"]))
        except (GroqError, ValidationError):
            flash(RETRY)
        except RuntimeError:
            if current_app.config["GROQ_API_KEY"]:
                flash(RETRY)
            else:
                sources = offline.search(question)
    return render_template(
        "guide.html",
        question=question,
        sources=basic_sources(sources) if sources is not None else None,
    )

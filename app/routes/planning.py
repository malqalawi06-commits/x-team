"""Steps 3 to 6: eligible courses, preferences, schedules and the final review."""
import re

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from groq import GroqError
from pydantic import ValidationError

from .. import db
from ..ai.backup import parse_request
from ..ai.choose import choose
from ..ai.understand import understand_request
from ..i18n import tr
from ..models import Day, ScheduleRequest, Wishes
from ..rules.checker import can_overload, check_eligibility, probation, rule_report
from ..rules.matching import match_courses
from ..rules.recommend import REASONS, best, candidates
from ..rules.scheduler import build_schedules, wish_items
from .auth import role_required
from .journey import needs_record

bp = Blueprint("planning", __name__)
SIDES = ("must", "want")  # conditions, preferences
IGNORE, ALL = "-", "*"


# --- Step 3 ---

@bp.get("/courses")
@role_required("student")
@needs_record
def courses(record):
    catalog, timetable = db.load_catalog(), db.load_timetable()
    items = check_eligibility(record, catalog, timetable) if timetable else []
    allowed = {e.course_code for e in items if e.allowed}
    return render_template(
        "courses.html", record=record, published=bool(timetable),
        by_code={c.code: c for c in catalog},
        eligible=[e for e in items if e.allowed and not e.conditional],
        conditional=[e for e in items if e.conditional],
        finished=[e for e in items if e.kind == "completed"],
        ineligible=[e for e in items if not e.allowed and e.kind != "completed"],
        unlocks={code: [c for c in catalog if code in c.prerequisites] for code in allowed},
    )


# --- Step 4 ---

@bp.route("/preferences", methods=["GET", "POST"])
@role_required("student")
@needs_record
def preferences(record):
    if not db.load_timetable():
        flash(tr("لم يُنشر جدول هذا الفصل بعد", "This semester's timetable is not published yet"))
        return redirect(url_for("planning.courses"))
    catalog, planning = db.load_catalog(), db.load_my_planning()
    if request.method == "POST":
        action = request.form.get("action")
        planning.chosen, planning.finalized, planning.ready = [], False, False
        planning.recommended = None
        if action == "read":
            planning.text = request.form.get("text", "").strip()[:1000]
            planning.request = _read(planning.text, catalog) if planning.text else None
        else:
            planning.request = _from_form(planning.request)
            open_questions = _questions(planning.request, catalog)
            waiting = planning.request.not_understood and not request.form.get("continue")
            if action == "generate" and not open_questions and not waiting:
                planning.request.not_understood = []
                planning.ready = True
                db.save_my_planning(planning)
                return redirect(url_for("planning.schedules"))
            if action == "generate":
                flash(tr("أجب عن الأسئلة المعلّمة أولًا", "Answer the marked questions first"))
        db.save_my_planning(planning)
        return redirect(url_for("planning.preferences") + "#understood")
    current = planning.request or _blank()
    return render_template(
        "preferences.html", planning=planning, current=current, catalog=catalog,
        sides=[("must", current.conditions), ("want", current.preferences)],
        summary=[(w, wish_items(_resolved(w, catalog), catalog).values())
                 for w in (current.conditions, current.preferences)],
        questions=_questions(current, catalog),
        resolved={"must": _resolved(current.conditions, catalog),
                  "want": _resolved(current.preferences, catalog)},
        names={c.code: c.name for c in catalog},
        choices=[c for c in catalog if c.code in {
            e.course_code for e in check_eligibility(record, catalog, db.load_timetable())
            if e.allowed}],
        notes=_notes(current, record), days=list(Day), max_hours=12 if probation(record) else 21,
        times=[f"{h:02}:{m:02}" for h in range(8, 22) for m in (0, 30)],
    )


def _read(text, catalog) -> ScheduleRequest:
    """Groq reads the message. If it cannot be reached, the simple reader does."""
    if current_app.config["GROQ_API_KEY"]:
        try:
            return understand_request(text, catalog)  # hides the name and number before sending
        except (GroqError, RuntimeError, ValidationError):
            pass
    flash(tr("قرأنا طلبك بقارئ مبسّط لأن الخدمة الذكية غير متاحة الآن. تأكد من كل بند.",
             "The smart reader is unavailable, so a simpler one read your request. "
             "Check every item."))
    return parse_request(text, catalog)


def _blank() -> ScheduleRequest:
    empty = Wishes(target_hours=None, earliest_start=None, latest_end=None, free_days=[],
                   wanted_courses=[], avoided_courses=[], avoid_difficult=False)
    return ScheduleRequest(conditions=empty, preferences=empty.model_copy(deep=True),
                           raise_gpa=False, not_understood=[])


def _questions(asked: ScheduleRequest, catalog) -> list[dict]:
    """Course names that match no course, or several. The student must choose."""
    questions = []
    for side, wishes in zip(SIDES, (asked.conditions, asked.preferences)):
        for kind, texts in (("take", wishes.wanted_courses), ("avoid", wishes.avoided_courses)):
            for n, text in enumerate(texts):
                found = match_courses(text, catalog)
                if len(found) != 1:
                    questions.append({"field": f"{side}_{kind}_{n}", "text": text, "kind": kind,
                                      "options": found or catalog, "known": bool(found)})
    return questions


def _resolved(wishes: Wishes, catalog) -> Wishes:
    """Only the courses that are already clear, as codes."""
    def clear(texts):
        found = [match_courses(text, catalog) for text in texts]
        return list(dict.fromkeys(f[0].code for f in found if len(f) == 1))
    return wishes.model_copy(update={"wanted_courses": clear(wishes.wanted_courses),
                                     "avoided_courses": clear(wishes.avoided_courses)})


def _from_form(old: ScheduleRequest | None) -> ScheduleRequest:
    """The corrected table. Anything that is not a valid value is left out."""
    catalog = db.load_catalog()
    known = {c.code for c in catalog}
    old = old or _blank()
    sides = []
    for side, before in zip(SIDES, (old.conditions, old.preferences)):
        def text(field):
            return request.form.get(f"{side}_{field}", "").strip()

        def time(field):
            return text(field) if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", text(field)) else None

        def chosen(kind, previous):
            codes = [c for c in request.form.getlist(f"{side}_{kind}") if c in known]
            for n, name in enumerate(previous):
                found = match_courses(name, catalog)
                if len(found) == 1:
                    continue  # its checkbox decided
                answer = text(f"{kind}_{n}")
                if answer in known:
                    codes.append(answer)
                elif answer == ALL:
                    codes += [c.code for c in found]
                elif answer != IGNORE:
                    codes.append(name)  # still an open question
            return list(dict.fromkeys(codes))

        hours = text("hours")
        sides.append(Wishes(
            target_hours=int(hours) if re.fullmatch(r"\d{1,2}", hours) and int(hours) else None,
            earliest_start=time("start"), latest_end=time("end"),
            free_days=[d for d in Day if d.value in request.form.getlist(f"{side}_day")],
            wanted_courses=chosen("take", before.wanted_courses),
            avoided_courses=chosen("avoid", before.avoided_courses),
            avoid_difficult=bool(text("easy")),
        ))
    return ScheduleRequest(conditions=sides[0], preferences=sides[1],
                           raise_gpa=bool(request.form.get("raise_gpa")),
                           not_understood=old.not_understood)


def _notes(asked: ScheduleRequest, record) -> list[str]:
    """Things worth knowing before generating. None of them stops the student."""
    hard, soft = asked.conditions, asked.preferences
    hours = hard.target_hours or soft.target_hours
    notes = []
    if not hours:
        notes.append(tr("لم تحدد عدد الساعات، فسنبحث عن أكبر عبء مسموح لك.",
                        "You gave no number of hours, so we will look for your largest "
                        "allowed load."))
    elif probation(record) and hours > 12:
        notes.append(tr("أنت تحت الإنذار الأكاديمي، والحد الأعلى لك 12 ساعة (المادة 5).",
                        "You are on academic probation, so your maximum is 12 hours (article 5)."))
    elif hours > 21:
        notes.append(tr("لا يجوز تجاوز 21 ساعة في أي حال (المادة 4).",
                        "No one may take more than 21 hours (article 4)."))
    elif hours > 18:
        notes.append(tr("أكثر من 18 ساعة يحتاج موافقة المرشد الأكاديمي. لم تُمنح هذه الموافقة بعد.",
                        "More than 18 hours needs your academic advisor's approval, which has "
                        "not been given yet.") if can_overload(record) else tr(
                        "أكثر من 18 ساعة يحتاج معدل 3.0 على الأقل وموافقة المرشد (المادة 4).",
                        "More than 18 hours needs a GPA of at least 3.0 and advisor approval "
                        "(article 4)."))
    elif hours < 12:
        notes.append(tr("الحد الأدنى 12 ساعة، إلا لمن يتخرج هذا الفصل (المادة 3).",
                        "The minimum is 12 hours, unless you graduate this semester (article 3)."))
    if hard.earliest_start and hard.latest_end and hard.earliest_start >= hard.latest_end:
        notes.append(tr("وقت البداية بعد وقت النهاية. صحّح أحدهما.",
                        "The start time is after the end time. Correct one of them."))
    if set(hard.wanted_courses) & set(hard.avoided_courses):
        notes.append(tr("المادة نفسها مطلوبة ومرفوضة معًا.",
                        "The same course is both wanted and avoided."))
    return notes


# --- Step 5 ---

def _recommend(planning, record, catalog, timetable):
    """(the recommended schedule, its facts), or None if no schedule is possible.

    The choice is made once and kept until the request, record or timetable changes.
    """
    options = candidates(planning.request, record, catalog, timetable)
    if not options:
        return None
    pairs = lambda schedule: [(s.course_code, s.section_id) for s in schedule.sections]
    kept = planning.recommended and planning.recommended.sections
    if kept not in [pairs(schedule) for schedule, _ in options]:
        planning.recommended = best(options)
        if current_app.config["GROQ_API_KEY"] and len(options) > 1:
            try:
                planning.recommended = choose(options, planning.request, record, catalog)
            except (GroqError, RuntimeError, ValidationError):
                pass
        db.save_my_planning(planning)
    return next(o for o in options if pairs(o[0]) == planning.recommended.sections)


def _same_times(a, b) -> bool:
    shape = lambda s: {(x.course_code, m.day, m.start) for x in s.sections for m in x.meetings} | {
        x.course_code for x in s.sections}
    return shape(a) == shape(b)


def _key(schedule) -> str:
    return ",".join(f"{s.course_code}:{s.section_id}" for s in schedule.sections)


@bp.route("/schedules", methods=["GET", "POST"])
@role_required("student")
@needs_record
def schedules(record):
    planning = db.load_my_planning()
    if not planning.ready or not planning.request:
        flash(tr("أخبرنا بما يناسبك أولًا", "Tell us what suits you first"))
        return redirect(url_for("planning.preferences"))
    catalog, timetable = db.load_catalog(), db.load_timetable()
    result = build_schedules(planning.request, record, catalog, timetable)
    advice = _recommend(planning, record, catalog, timetable)
    options = list(result.schedules)
    same = next((s for s in options if advice and _same_times(s, advice[0])), None)
    if advice:
        # First on the page. If the student's own options include it, it is only marked.
        options = [same or advice[0], *(s for s in options if s is not same)]
    if request.method == "POST":
        # Only a schedule built just now can be chosen, whatever the form says.
        for schedule in options:
            if _key(schedule) == request.form.get("schedule"):
                planning.chosen = [(s.course_code, s.section_id) for s in schedule.sections]
                planning.finalized = False
                db.save_my_planning(planning)
                return redirect(url_for("planning.review"))
        flash(tr("هذا الجدول لم يعد متاحًا. اختر من الجداول الحالية",
                 "That schedule is no longer available. Choose one of these"))
        return redirect(url_for("planning.schedules"))
    hard, soft = planning.request.conditions, planning.request.preferences
    chosen = [tuple(c) for c in planning.chosen]
    return render_template(
        "schedules.html", result=result, options=options, extra=bool(advice and not same),
        advice=[REASONS[r](advice[1]) for r in planning.recommended.reasons] if advice else [],
        raise_gpa=planning.request.raise_gpa, key=_key, week=week, facts=facts,
        difficulty={c.code: c.difficulty for c in catalog},
        conditions=wish_items(_resolved(hard, catalog), catalog).values(),
        preferences=wish_items(_resolved(soft, catalog), catalog).values(),
        is_chosen=lambda s: [(x.course_code, x.section_id) for x in s.sections] == chosen,
    )


def facts(sections) -> dict:
    """Days on campus and the first and last lecture, to compare schedules."""
    meetings = [m for s in sections for m in s.meetings]
    return {"days": len({m.day for m in meetings}),
            "start": min((m.start for m in meetings), default=None),
            "end": max((m.end for m in meetings), default=None)}


def week(sections) -> dict:
    """Positions for the weekly timetable, in percent of its height.

    Sunday to Thursday always show, so a free day is easy to see. Friday and Saturday
    show only when a section really meets then.
    """
    meetings = [(m, s) for s in sections for m in s.meetings]
    if not meetings:
        return {}
    first = min(m.start for m, _ in meetings) // 60
    last = -(-max(m.end for m, _ in meetings) // 60)
    span = (last - first) * 60
    used = {m.day for m, _ in meetings}
    colors = {s.course_code: i % 7 for i, s in enumerate(sections)}
    return {
        "hours": list(range(first, last)),
        "days": [
            (day, [{"section": s, "start": m.start, "end": m.end, "color": colors[s.course_code],
                    "top": round((m.start - first * 60) / span * 100, 2),
                    "height": round((m.end - m.start) / span * 100, 2)}
                   for m, s in sorted(meetings, key=lambda x: x[0].start) if m.day == day])
            for day in Day if day in used or day.value not in ("fri", "sat")
        ],
    }


# --- Step 6 ---

def chosen_sections() -> list:
    """The adopted sections, or [] if there are none or the timetable changed."""
    planning = db.load_my_planning()
    offered = {(s.course_code, s.section_id): s for s in db.load_timetable()}
    sections = [offered.get(tuple(key)) for key in planning.chosen]
    return sections if planning.ready and None not in sections else []


@bp.route("/review", methods=["GET", "POST"])
@role_required("student")
@needs_record
def review(record):
    planning = db.load_my_planning()
    catalog, timetable = db.load_catalog(), db.load_timetable()
    sections = chosen_sections()
    if not sections:
        flash(tr("اختر جدولًا أولًا", "Choose a schedule first"))
        return redirect(url_for("planning.schedules"))
    report = rule_report(sections, record, catalog, timetable)
    valid = all(line.status != "failed" for line in report)
    if request.method == "POST":
        planning.finalized = valid and request.form.get("action") == "confirm"
        db.save_my_planning(planning)
        return redirect(url_for("planning.review"))
    hours = sum(s.credits for s in sections)
    return render_template(
        "final.html", sections=sections, hours=hours, report=report, valid=valid,
        finalized=planning.finalized and valid, week=week(sections), approval=hours > 18,
        pending=[line for line in report if line.status == "pending"],
    )

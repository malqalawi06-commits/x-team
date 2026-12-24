"""The recommended schedule: valid, honest about the request, and never changing by itself."""
import re

import pytest
from groq import GroqError

from app import db
from app.ai import choose as chooser
from app.models import Day, ScheduleRequest, Wishes
from app.routes import planning
from app.rules.checker import check_schedule
from app.rules.recommend import best, candidates
from tests.test_every_schedule import EMPTY, case  # noqa: F401
from tests.test_journey import SARA, SARA_EN, confirmed, generate, publish, text  # noqa: F401


def request(raise_gpa=False, **wishes):
    return ScheduleRequest(conditions=Wishes(**EMPTY | wishes), preferences=Wishes(**EMPTY),
                           raise_gpa=raise_gpa, not_understood=[])


@pytest.mark.parametrize("goal", [False, True])
@pytest.mark.parametrize("wishes", [{}, {"target_hours": 24}, {"target_hours": 12},
                                    {"free_days": list(Day)[:5]}, {"earliest_start": "11:00"}])
def test_every_candidate_follows_the_rules(case, goal, wishes):  # noqa: F811
    record, catalog, timetable = case
    options = candidates(request(goal, **wishes), record, catalog, timetable)
    assert options and options == candidates(request(goal, **wishes), record, catalog, timetable)
    for schedule, facts in options:
        assert not check_schedule(schedule.sections, record, catalog, timetable)
        assert schedule.total_hours <= (12 if record.gpa < 2 else 18)
        if "request" in facts["true"]:
            assert not schedule.unmet_preferences
    if wishes.get("target_hours") == 24:
        assert "24" in best_schedule(options).unmet_preferences[0]


def best_schedule(options):
    keys = best(options).sections
    return next(s for s, _ in options
                if [(x.course_code, x.section_id) for x in s.sections] == keys)


def test_raising_the_gpa_means_a_lighter_schedule(case):  # noqa: F811
    record, catalog, timetable = case
    level = {c.code: c.difficulty for c in catalog}
    weight = lambda s: sum(level[x.course_code] * x.credits for x in s.sections)
    usual = best_schedule(candidates(request(), record, catalog, timetable))
    light = best_schedule(candidates(request(True), record, catalog, timetable))
    assert weight(light) <= weight(usual) and light.difficult_courses <= usual.difficult_courses


@pytest.mark.parametrize("lang, words, mark", [("ar", SARA, "موصى به"),
                                               ("en", SARA_EN, "Recommended")])
def test_the_page(confirmed, lang, words, mark):  # noqa: F811
    page = generate(confirmed, words, lang).text
    cards = page.split('<article class="card option')[1:]
    assert 1 <= len(cards) <= 4
    assert mark in cards[0] and not any(mark in card for card in cards[1:])
    for card in cards:
        assert card.index('class="sections"') < card.index('class="week"') < card.index(
            'class="notes"') < card.index("<details>")
        days = re.findall(r'<div class="day"><b>([^<]+)</b>', card)
        assert days[:5] == (["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس"] if lang == "ar"
                            else ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"])
        assert len(days) == 5


def test_groq_only_picks_from_the_list(app, confirmed, monkeypatch):  # noqa: F811
    app.config["GROQ_API_KEY"] = "fake"
    sent = []

    def answer(instructions, data, shape):
        sent.append(data)
        return shape(choice=1, reasons=["repeats", "on_plan"])  # nothing is repeated

    monkeypatch.setattr(planning, "understand_request",
                        lambda *a: (_ for _ in ()).throw(GroqError("down")))
    monkeypatch.setattr(chooser, "ask", answer)
    chooser._ask.cache_clear()
    page = generate(confirmed, SARA)
    assert len(sent) == 1 and "Sara" not in sent[0] and '"grades"' in sent[0]
    assert "تعيد مادة" not in text(page) and "خطة التخصص" in text(page)
    chooser._ask.cache_clear()
    monkeypatch.setattr(chooser, "ask", lambda *a: 1 / 0)
    assert confirmed.get("/schedules").text == page.text  # kept, not asked again


@pytest.mark.parametrize("reply", [GroqError("down"), 99, -1])
def test_without_a_usable_answer_the_score_decides(app, confirmed, monkeypatch, reply):  # noqa: F811
    app.config["GROQ_API_KEY"] = "fake"

    def answer(instructions, data, shape):
        if isinstance(reply, Exception):
            raise reply
        return shape(choice=reply, reasons=[])

    monkeypatch.setattr(planning, "understand_request",
                        lambda *a: (_ for _ in ()).throw(GroqError("down")))
    monkeypatch.setattr(chooser, "ask", answer)
    chooser._ask.cache_clear()
    assert "موصى به" in generate(confirmed, SARA).text


def test_the_recommended_schedule_can_be_adopted(confirmed):  # noqa: F811
    page = generate(confirmed, "بدي 12 ساعة والأحد فاضي والثلاثاء فاضي والخميس فاضي")
    key = re.findall(r'name="schedule" value="([^"]+)"', page.text)[0]
    assert confirmed.post("/schedules", data={"schedule": key}).location == "/review"
    assert confirmed.get("/review").status_code == 200


def test_the_aim_is_read_and_a_new_request_starts_over(confirmed):  # noqa: F811
    generate(confirmed, "بدي أرفع معدلي")
    with confirmed:
        confirmed.get("/")
        mine = db.load_my_planning()
        assert mine.request.raise_gpa and mine.recommended
    assert "رفع المعدل" in confirmed.get("/schedules").text
    confirmed.post("/preferences", data={"action": "read", "text": "I want 15 hours"})
    with confirmed:
        confirmed.get("/")
        assert not db.load_my_planning().recommended


def test_arabic_pages_have_no_english_interface_text(confirmed):  # noqa: F811
    """Codes, grades, rooms and the brand may be Latin. Day codes such as thu may not."""
    generate(confirmed, SARA)
    for path in ("/", "/record/upload", "/record/review", "/courses", "/preferences",
                 "/schedules", "/advisor", "/guide"):
        page = confirmed.get(path).text
        page = page[page.index("<body"):]
        for marked in (r"<bdi.*?</bdi>", r"<option.*?</option>", r"<title.*?</title>",
                       r'<a class="brand".*?</a>', r'<button class="quiet" lang.*?</button>'):
            page = re.sub(marked, "", page, flags=re.S)
        words = set(re.findall(r"[A-Za-z]{2,}", re.sub(r"<[^>]+>", " ", page)))
        assert words <= {"PDF", "PNG", "JPG", "UTC"}, (path, words)


@pytest.mark.parametrize("words", ["ما بدي محاضرات قبل الساعة 9", "ما بدي دوام قبل التسعة",
                                   "لا أريد محاضرات قبل الساعة 9 صباحا", "nothing before 9 am"])
def test_nothing_before_nine_is_kept(confirmed, words):  # noqa: F811
    page = generate(confirmed, words).text
    assert "تحتاج إلى توضيح" not in page
    with confirmed:
        confirmed.get("/")
        assert db.load_my_planning().request.conditions.earliest_start == "09:00"
    own = [c for c in page.split('<article class="card option')[1:] if "يختلف عن طلبك" not in c]
    assert own and not any(re.search(r"\b08:\d\d–", card) for card in own)

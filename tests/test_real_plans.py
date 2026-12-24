"""Plans as students download them: .aspx names, Arabic digits and Arabic grades."""
import io
from pathlib import Path

import pytest

from app.files.plan import build_record, clean_grade, read_plan
from app.files.tables import BadFile, read_catalog
from app.models import StudentRecord
from app.routes import offline
from app.routes.student import reconcile

DATA = Path(__file__).parents[1] / "data"
CATALOG = read_catalog((DATA / "catalog.csv").read_bytes())
REPORT_CATALOG = read_catalog((DATA / "report-sample" / "catalog.csv").read_bytes())
REPORT = (DATA / "report-sample" / "plan-report.pdf").read_bytes()


def test_a_pdf_named_aspx_is_read():
    record = read_plan((DATA / "plans" / "s1001-plan.pdf").read_bytes(), "reports.aspx", CATALOG)
    assert len(record.courses) == 20


def test_an_empty_aspx_page_is_explained():
    with pytest.raises(BadFile, match="صفحة ويب"):
        read_plan(b"<h1>No Files To Display</h1>", "reports.aspx", CATALOG)


@pytest.mark.parametrize("text, grade", [
    ("أ", "A"), ("ا", "A"), ("ب+", "B+"), ("+ب", "B+"), ("ج-", "C-"), ("د", "D"),
    ("هـ", "F"), ("A-", "A-"), ("تدرس", "تدرس"), ("W", "W"),
])
def test_arabic_grades(text, grade):
    assert clean_grade(text) == grade


def test_arabic_digits_match_the_catalog():
    course = CATALOG[0]
    arabic = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
    record = build_record([{
        "code": course.code.translate(arabic), "name": course.name, "grade": "ب+",
        "credits": str(course.credits).translate(arabic), "term": "٢٠٢٥-١",
    }], CATALOG)
    taken = record.courses[0]
    assert (taken.code, taken.grade, taken.term) == (course.code, "B+", "2025-1")
    assert not record.questions
    csv = (DATA / "catalog.csv").read_text(encoding="utf-8-sig").replace(
        course.code, course.code.translate(arabic))
    assert read_catalog(csv.encode())[0].code == course.code


def report_words():
    import pymupdf
    import unicodedata
    with pymupdf.open(stream=io.BytesIO(REPORT), filetype="pdf") as doc:
        return [(round(x), round(y), unicodedata.normalize("NFKC", w))
                for x, y, _, _, w, *_ in doc[0].get_text("words")]


def test_report_numbers_are_right_whichever_way_they_are_stored():
    courses = {c.code: c for c in REPORT_CATALOG}
    results = []
    for turn in (1, -1):
        words = [(x, y, w[::turn] if w.replace("٫", "").isdigit() else w)
                 for x, y, w in report_words()]
        record = StudentRecord(courses=[])
        offline.report(words, courses, record)
        results.append(record)
    assert results[0] == results[1]
    assert (results[0].printed_gpa, results[0].printed_hours) == (2.83, 110)


def test_the_wrong_catalog_gives_one_clear_message(tmp_path):
    from app import create_app
    app = create_app({"TESTING": True, "SECRET_KEY": "x", "DATABASE": str(tmp_path / "t.db")})
    with app.test_request_context():
        for catalog, count in ((CATALOG, 1), (REPORT_CATALOG, 0)):
            record = offline.read_report(REPORT, catalog, BadFile("x"))
            _, issues = reconcile(record, catalog)
            assert len(issues) == count, issues

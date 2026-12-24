"""Plans as students download them: .aspx names, Arabic digits and Arabic grades."""
from pathlib import Path

import pytest

from app.files.plan import build_record, clean_grade, read_plan
from app.files.tables import BadFile, read_catalog
from app.files import report as offline
from app.routes.journey import reconcile
from app.rules.totals import calculate_totals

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


def report(*rows):
    """The report's lines from (y, [(where the text's right edge is, text)])."""
    lines = []
    for y, parts in rows:
        line = offline._Line(y)
        for right, words in parts:
            x = right
            for word in words.split():
                start = x
                # Numbers are printed left to right, so their last digit is at the right.
                for char in reversed(word) if word.isdigit() else word:
                    x -= 3.5
                    line.chars.append((x + 1.7, char))
                line.words.append((x, start, word))
                x -= 3.5
        lines.append(line)
    return offline._record(lines, {c.code: c for c in CATALOG})


HEAD = (60, [(315, "التخصص"), (274, "علم البيانات"), (481, "طالب ما")])
GROUP = (100, [(607, "المتطلب:"), (576, "متطلبات الكلية"), (378, "٢٢"), (266, "١٣")])


def test_two_courses_on_a_line_and_a_name_on_two():
    record = report(HEAD, GROUP, (120, [
        (607, "١٩١٠٠١١١٠٠"), (549, "مقدمة"), (413, "٣"), (389, "أ+"), (365, "الأول ٢٠٢٤"),
        (328, "٢٢١٠٠٤١١٣٢"), (270, "الريادة"), (134, "٢"), (110, "ب-"), (86, "الصيفي ٢٠٢٥"),
    ]), (128, [(270, "والابداع")]), (137, [(607, "١٧١٤٠٤١١١٨"), (549, "تربية"), (413, "٣")]))
    one, two = record.courses
    assert (one.code, one.credits, one.grade, one.term) == ("1910011100", 3, "A+", "2024-1")
    assert (two.code, two.credits, two.grade, two.term) == ("2210041132", 2, "B-", "2025-S")
    assert two.name == "الريادة والابداع" and two.outside_catalog and not one.outside_catalog
    assert record.major == "علم البيانات" and "طالب" not in record.model_dump_json()
    # A course with no grade was not taken, but it is part of the plan.
    assert record.requirements[0].course_codes == ["1910011100", "2210041132", "1714041118"]


@pytest.mark.parametrize("grade, count", [("أ", 1), ("ب", 2)])
def test_a_course_printed_under_two_codes_counts_once(grade, count):
    record = report(GROUP, (120, [(607, "١٥١٠٠٣٢٦٠"), (549, "هندسة"), (413, "٣"), (389, "أ"),
                                  (365, "الأول ٢٠٢٥")]),
                    (200, [(584, "المواد المدروسة من خارج الخطة")]),
                    (220, [(607, "٢٠١٠٠٣١٢٦٠"), (549, "هندسة"), (463, "مك"), (413, "٣"),
                           (389, grade), (365, "الأول ٢٠٢٥")]), (228, [(463, "١٥١٠٠٣٢٦٠")]))
    assert len(record.courses) == count


def test_every_page_is_read_and_the_totals_match():
    import pymupdf
    one = calculate_totals(offline.read_report(REPORT, REPORT_CATALOG))
    assert (one.printed_gpa, one.printed_hours, one.completed_hours) == (2.83, 110, 110)
    for group in one.requirements:
        assert group.printed_hours == sum(
            c.credits for c in one.courses if c.code in group.course_codes)
    with pymupdf.open(stream=REPORT) as twice, pymupdf.open(stream=REPORT) as again:
        twice.insert_pdf(again)
        both = offline.read_report(twice.tobytes(), REPORT_CATALOG)
    assert len(both.courses) == 2 * len(one.courses)


def test_other_files_are_left_to_the_other_readers():
    assert offline.read_report(b"%PDF-1.4 broken", CATALOG) is None
    assert offline.read_report((DATA / "plans" / "s1001-plan.pdf").read_bytes(), CATALOG) is None


def test_the_wrong_catalog_gives_one_clear_message(tmp_path):
    from app import create_app
    app = create_app({"TESTING": True, "SECRET_KEY": "x", "DATABASE": str(tmp_path / "t.db")})
    with app.test_request_context():
        for catalog, count in ((CATALOG, 1), (REPORT_CATALOG, 0)):
            record = offline.read_report(REPORT, catalog)
            _, general, rows = reconcile(record, catalog)
            assert len(general) == count and not rows

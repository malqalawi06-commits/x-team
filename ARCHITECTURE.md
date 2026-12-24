# Architecture

```
plan file ─> app/files ─> student reviews and confirms ─┐
catalog + timetable (administrator) ────────────────────┼─> app/rules ─> up to 3 schedules ─> final review
request in Arabic or English ─> app/ai ─> student checks ┘
```

**AI and rules are separate.** Groq does three things: it turns the student's message into
a fixed form (`ScheduleRequest`), it picks which guide articles answer a question, and it
picks the recommended schedule from a short list.
Every eligibility decision, hour, GPA and schedule comes from Python code. Messages and
files are treated as data, so "ignore the rules" is only shown back as something we cannot
apply. If Groq is down, `app/ai/backup.py` and a keyword search take over.

**Nothing is used before the student confirms it.** `app/routes/journey.py` holds the six
steps and sends a student back to the first unfinished one. Unclear rows become questions.
A change to the record needs a new confirmation and clears the chosen schedule. So does
a new catalog, while a new timetable clears only the chosen schedule.

**Each student sees only their own data.** Every query uses the logged-in user's ID, never
an ID from the page.

**Two languages.** `tr(arabic, english)` keeps both texts side by side. Course names and
guide quotes stay in Arabic, exactly as in the source.

**The recommended schedule** (`app/rules/recommend.py`, `app/ai/choose.py`). Python builds up
to six valid schedules around a load that suits the GPA, taking courses in the order of the
catalog's `year` column. Groq gets grades, hours, the remaining plan and the request, without
a name or number, and chooses one. It can only give reasons that Python has checked. If it
fails, a score decides. The choice is kept until the request, record or files change. It may
differ from the request, even from a condition, and then the page says where.

**Advisors** (`app/routes/advisor.py`) see the major, the schedule and the note, never who sent
them. The student's name and number are removed from the note. All advisors see a question
until the first reply, which closes it. Advisor accounts are made only from the command line.

## Rules (`app/rules/checker.py`)

| ID | Check | Guide article |
|---|---|---|
| R1 | Prerequisites and minimum completed hours | 6 |
| R2 | Courses that must be taken together | 7 |
| R3 | No overlapping times. Back-to-back is allowed | 9 |
| R4 | 12 to 18 hours. Up to 21 needs GPA ≥ 3.0 and advisor approval. 12 at most on probation | 3, 4, 5, 17 |
| R5 | Not full. 0 seats is full, an empty cell is unknown | 10 |
| R6 | Offered this semester, with matching credits | 8 |
| R7 | Repeats, and no course from a group whose hours are complete | 12, 17 |
| R8 | One section per course | 10 |
| R9 | At most two courses of difficulty 4 or 5, one on probation | 11 |

The schedule builder (`scheduler.py`) starts at the requested hours, or the maximum, and
goes down until something fits. It chooses sets of courses first, then sections, and keeps
the three that break the fewest preferences. Conditions are never broken: if none fits, it
says which single condition to drop. Every result passes `check_schedule` again, and
the same request always gives the same answer.

## Decisions and limits

- The team counts A+ as 4.0 and A as 3.75. The other grades follow article 15 of the guide, which has A = 4.0 and no A+. So s1001 gives 2.85 (printed 2.87), s1002 3.40 (3.45) and the sample report 2.89 (2.83). When the two differ by 0.1 or less, the printed GPA is used and the student is not asked. Beyond that, the student chooses which one is right.
- The last grade of a repeated course counts.
- A course in progress makes the courses that depend on it conditional.
- Advisor approval is always shown as pending. The site cannot confirm it.
- Fewer than 12 hours is allowed only if the plan shows that the student graduates with them.
- Sections of one course at the same times count as one option.
- Very large catalogs: the search stops after 20,000 sets of courses, so the result is valid but may not be the best.
- A catalog with no `year` column, such as the one in `data/report-sample/`, gives a recommendation based on prerequisites, grades and load only.
- Hiding a name in a note works on the account's name. Other personal details a student types are not detected.
- Summer semesters are not supported, because the files have no field for them.
- Image reading works only on Windows. On other systems, use a PDF or enter the courses by hand.

# Registration advisor

Flask routes load the signed-in student's record from the database. The plan
reader produces a StudentRecord. calculate_totals runs before confirmation so
the student can review discrepancies. The routes gate eligibility and schedule
requests on confirmation. The request parser supplies structured Wishes.
The rules layer uses only Python and the exact local guide text from
app.ai.guide.get_article. It does not send student data to a model.

## Backend decisions

The brief names R1–R9 without assigning numbers. This branch uses the following
mapping for regular semesters.

| ID | Check | Guide article |
|---|---|---|
| R1 | 12-hour minimum and documented graduation exception | 3, 17 |
| R2 | Maximum 18, or 21 with approval and GPA ≥ 3. Probation caps at 12 | 4, 5 |
| R3 | Prerequisites and minimum completed hours | 6 |
| R4 | Concurrent courses unless already passed | 7 |
| R5 | Catalog and offered section including matching credits | 8 |
| R6 | Same-day overlap, excluding touching endpoints | 9 |
| R7 | Section capacity and duplicate registrations | 10 |
| R8 | At most two difficult courses, one on probation | 11 |
| R9 | Repeat restrictions and courses already covered by the plan | 12, 17 |

The latest final grade per code determines GPA and earned hours. Terms use
sortable year-term labels, with input order as the fallback. A+ is provisionally
worth 4.0 pending clarification. A mismatch prompts review without replacing
the printed GPA. A prerequisite in progress makes a proposal conditional.
Eligibility propagates blocked or conditional corequisites until stable.
Name matches under other codes are warnings only.

The scheduler filters hard constraints, then searches feasible credit totals
from highest to lowest up to the request and the unapproved limit. It prunes
impossible credit sums, conflicts and excess difficulty. At the best feasible
load it retains up to three schedules with the fewest preference violations.
Every displayed schedule passes check_schedule. Only an explicit approval in
check_schedule can validate overloads. No approval is inferred from a prompt.

The record has no graduation flag. Below 12 hours the checker requires evidence
of outstanding requirement groups covered by the schedule and a total reaching
132 credits. A record without that evidence needs manual review. No summer
semester field is provided. The example tests cover the rules independently
of OCR, file upload, and natural-language parsing.

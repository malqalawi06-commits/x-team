# Registration advisor

Flask routes load the signed-in student's record from the database. The plan
reader produces a StudentRecord. calculate_totals runs before confirmation so
the student can review discrepancies. The routes gate eligibility and schedule
requests on confirmation. The request parser supplies structured Wishes.
The rules layer uses only Python and the exact local guide text from
app.ai.guide.get_article. It does not send student data to a model.

## Backend decisions

The rule IDs follow the requirements sheet for regular semesters.

| ID | Check | Guide article |
|---|---|---|
| R1 | Prerequisites and minimum completed hours required by a course | 6 |
| R2 | Concurrent courses unless already passed | 7 |
| R3 | Same-day overlap, excluding touching endpoints | 9 |
| R4 | 12-hour minimum with a documented graduation exception. Maximum 18, or 21 with approval and GPA ≥ 3. Probation caps at 12 | 3, 4, 5, 17 |
| R5 | Section capacity | 10 |
| R6 | Catalog and offered section including matching credits | 8 |
| R7 | Repeat restrictions and courses already covered by the plan | 12, 17 |
| R8 | One section per course | 10 |
| R9 | At most two difficult courses, one on probation | 11 |

The project uses the Hashemite University grade scale (article 16 of its
bachelor regulations). A repeated course uses the highest numeric grade and
counts earned hours once. The project allows retakes through C inclusive.
Differences in printed GPA or earned hours prompt separate review questions.
The original printed values are preserved. A prerequisite in progress makes
a proposal conditional.
Eligibility propagates blocked or conditional corequisites until stable.
Name matches under other codes are warnings only.

The scheduler filters hard constraints, then searches feasible credit totals
from highest to lowest up to the request and the unapproved limit. It prunes
impossible credit sums, conflicts and excess difficulty. At the best feasible
load it retains up to three schedules with the fewest preference violations.
Every displayed schedule passes check_schedule. Website suggestions use the
regular load limits and quote the applicable basic rules. The checker can
evaluate graduation and overload exceptions for callers outside the website.

The record has no graduation flag. Below 12 hours the checker requires evidence
of outstanding requirement groups covered by the schedule and a total reaching
132 credits. A record without that evidence needs manual review. No summer
semester field is provided. The example tests cover the rules independently
of OCR, file upload, and natural-language parsing.

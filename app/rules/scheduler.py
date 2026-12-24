"""Builds up to three valid schedules. The same input always gives the same result."""
from ..i18n import ar_hours, day_name, listed, tr
from ..models import Course, Schedule, ScheduleRequest, ScheduleResult, Section, StudentRecord
from .checker import (HARD, MAX_HOURS, MIN_HOURS, OVERLOAD_GPA, OVERLOAD_HOURS,
                      PROBATION_HOURS, SOURCES, can_overload, check_eligibility, check_schedule,
                      cite, extra_electives, graduating_hours, history, max_hard, overlap,
                      probation)
from .matching import match_courses

# Limits on the search, so an odd timetable cannot hang the page. They count
# steps, not seconds, to keep the result the same on every computer.
MAX_SETS, MAX_STEPS = 20_000, 3_000


def minutes(value):
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def wish_items(wishes, catalog) -> dict[tuple, str]:
    """Every wish as {key: text}. The keys are what the search counts."""
    names = {c.code: c.name for c in catalog}
    items = {}
    if wishes.target_hours is not None:
        items["hours"] = tr(ar_hours(wishes.target_hours),
                            f"{wishes.target_hours} credit hours")
    if wishes.earliest_start:
        items["start"] = tr(f"لا محاضرات قبل {wishes.earliest_start}",
                            f"No lectures before {wishes.earliest_start}")
    if wishes.latest_end:
        items["end"] = tr(f"الانتهاء بحلول {wishes.latest_end}",
                          f"Finish by {wishes.latest_end}")
    for day in wishes.free_days:
        items["day", day.value] = tr(f"{day_name(day)} فارغ", f"{day_name(day)} free")
    if wishes.avoid_difficult:
        items["easy"] = tr("تجنب المواد الصعبة", "Avoid difficult courses")
    for code in wishes.wanted_courses:
        items["want", code] = tr(f"تسجيل «{names.get(code, code)}»",
                                 f"Take «{names.get(code, code)}»")
    for code in wishes.avoided_courses:
        items["avoid", code] = tr(f"بدون «{names.get(code, code)}»",
                                  f"Without «{names.get(code, code)}»")
    return items


def _broken(section, wishes, course) -> frozenset:
    """Which wishes this section goes against."""
    keys = set()
    for m in section.meetings:
        if m.day in wishes.free_days:
            keys.add(("day", m.day.value))
        if wishes.earliest_start and m.start < minutes(wishes.earliest_start):
            keys.add("start")
        if wishes.latest_end and m.end > minutes(wishes.latest_end):
            keys.add("end")
    if wishes.avoid_difficult and course.difficulty >= HARD:
        keys.add("easy")
    if course.code in wishes.avoided_courses:
        keys.add(("avoid", course.code))
    return frozenset(keys)


def _with_codes(wishes, catalog):
    """Names become codes. Returns the copy and the names that match nothing, or too much."""
    wishes, unknown = wishes.model_copy(deep=True), []
    wanted, avoided = [], []
    for text in wishes.wanted_courses:
        found = match_courses(text, catalog)
        if len(found) == 1:
            wanted.append(found[0].code)
        else:
            unknown.append(text)
    for text in wishes.avoided_courses:
        found = match_courses(text, catalog)
        avoided += [c.code for c in found]
        if not found:
            unknown.append(text)
    wishes.wanted_courses = list(dict.fromkeys(wanted))
    wishes.avoided_courses = list(dict.fromkeys(avoided))
    return wishes, unknown


def build_schedules(
    request: ScheduleRequest, record: StudentRecord, catalog: list[Course],
    timetable: list[Section],
) -> ScheduleResult:
    hard, unknown = _with_codes(request.conditions, catalog)
    soft, unknown_soft = _with_codes(request.preferences, catalog)
    if unknown:
        # Going on would silently ignore a condition.
        return ScheduleResult(schedules=[], message=tr(
            f"لم نحدد المادة المقصودة: {listed(unknown)}. اخترها من القائمة.",
            f"We could not tell which course you mean: {listed(unknown)}. Choose it from the list."))
    result = _Search(hard, soft, record, catalog, timetable).run()
    for schedule in result.schedules:
        schedule.unmet_preferences += [
            tr(f"«{text}»: لا توجد مادة واحدة بهذا الاسم", f"«{text}»: no single course has this name")
            for text in unknown_soft]
    if not result.schedules:
        result.suggestions = _what_would_help(hard, soft, record, catalog, timetable)
    return result


def _what_would_help(hard, soft, record, catalog, timetable) -> list[str]:
    """Tries again without each condition, one at a time."""
    found = []
    for key, text in wish_items(hard, catalog).items():
        looser = hard.model_copy(deep=True)
        if key == "hours":
            looser.target_hours = None
        elif key == "start":
            looser.earliest_start = None
        elif key == "end":
            looser.latest_end = None
        elif key == "easy":
            looser.avoid_difficult = False
        elif key[0] == "day":
            looser.free_days = [d for d in looser.free_days if d.value != key[1]]
        elif key[0] == "want":
            looser.wanted_courses.remove(key[1])
        else:
            looser.avoided_courses.remove(key[1])
        result = _Search(looser, soft, record, catalog, timetable).run()
        if result.schedules:
            hours = result.schedules[0].total_hours
            found.append(tr(f"إذا تخليت عن شرط «{text}»، يصبح جدول من {ar_hours(hours)} ممكنًا",
                            f"Without the condition «{text}», a {hours}-hour schedule is possible"))
    return found


class _Search:
    def __init__(self, hard, soft, record, catalog, timetable, rank=None):
        """rank(code) puts courses in another order of importance, lowest first."""
        self.hard, self.soft, self.record = hard, soft, record
        self.catalog, self.timetable = catalog, timetable
        self.courses = {c.code: c for c in catalog}
        self.eligible = {e.course_code: e for e in check_eligibility(record, catalog, timetable)}
        self.passed, self.active, _ = history(record)
        self.required, self.preferred = set(hard.wanted_courses), set(soft.wanted_courses)

        # The open sections of each allowed course, with the preferences each one breaks.
        self.options: dict[str, list[tuple[frozenset, Section]]] = {}
        for s in sorted(timetable, key=lambda s: (s.course_code, s.section_id)):
            item, course = self.eligible.get(s.course_code), self.courses.get(s.course_code)
            if (item and item.allowed and s.credits == course.credits
                    and (s.seats is None or s.seats > 0) and not _broken(s, hard, course)):
                self.options.setdefault(course.code, []).append((_broken(s, soft, course), s))
        for code, sections in self.options.items():
            # Two sections at the same times are one choice, not two different schedules.
            # The one whose free seats are published is the safer of the two.
            sections.sort(key=lambda option: (len(option[0]), option[1].seats is None))
            different = {}
            for option in sections:
                times = frozenset((m.day, m.start, m.end) for m in option[1].meetings)
                different.setdefault(times, option)
            self.options[code] = list(different.values())

        unlocks = {c.code: sum(c.code in other.prerequisites for other in catalog)
                   for c in catalog}
        self.order = sorted(self.options, key=lambda code: (
            code not in self.required, code not in self.preferred,
            rank(code) if rank else 0,
            any(key != "start" for key in self.unavoidable(code)),
            code in self.passed, self.eligible[code].conditional, -unlocks[code], code))

    def unavoidable(self, code) -> frozenset:
        """Preferences that every open section of this course breaks."""
        return frozenset.intersection(*(broken for broken, _ in self.options[code]))

    # --- Hours ---

    def limit(self):
        """(the most hours to look for, why the request was cut down or None)"""
        target = self.hard.target_hours or self.soft.target_hours
        if probation(self.record):
            return PROBATION_HOURS, tr("الحد الأعلى تحت الإنذار الأكاديمي 12 ساعة",
                                       "academic probation limits you to 12 hours")
        if target and target > MAX_HOURS:
            if can_overload(self.record) and target <= OVERLOAD_HOURS:
                return target, None
            if can_overload(self.record):
                return MAX_HOURS, tr(
                    f"الحد الأعلى {ar_hours(MAX_HOURS)}، ويصل إلى {OVERLOAD_HOURS} فقط بموافقة المرشد",
                    f"the maximum is {MAX_HOURS} hours, or {OVERLOAD_HOURS} with advisor approval")
            return MAX_HOURS, tr(
                f"الحد الأعلى {ar_hours(MAX_HOURS)}، والزيادة تحتاج معدل {OVERLOAD_GPA} وموافقة المرشد",
                f"the maximum is {MAX_HOURS} hours. More needs a GPA of {OVERLOAD_GPA} and "
                "advisor approval")
        return MAX_HOURS, None

    def run(self) -> ScheduleResult:
        for code in sorted(self.required - self.options.keys()):
            item = self.eligible[code]
            why = item.reason if not item.allowed else tr(
                "لا توجد شعبة مفتوحة لها تناسب شروطك", "no open section fits your conditions")
            return ScheduleResult(schedules=[], message=tr(
                f"لا يمكن تسجيل «{self.courses[code].name}»: {why}.",
                f"«{self.courses[code].name}» cannot be registered: {why}."))

        limit, cut = self.limit()
        target = self.hard.target_hours or self.soft.target_hours
        final = graduating_hours(self.record)
        if target and target < MIN_HOURS and target != final:
            if self.hard.target_hours:
                return ScheduleResult(schedules=[], message=tr(
                    f"طلبت {ar_hours(target)}، والحد الأدنى للعبء الدراسي {ar_hours(MIN_HOURS)}.",
                    f"You asked for {target} hours. The minimum load is {MIN_HOURS} hours."))
            target = MIN_HOURS
        ceiling = min(limit, target or limit)
        candidates = [h for h in range(ceiling, MIN_HOURS - 1, -1)]
        if final and final < MIN_HOURS and final <= ceiling:
            candidates.append(final)
        for hours in candidates:
            best = self.schedules(hours)
            if best:
                return ScheduleResult(schedules=[self.present(s, hours) for s in best],
                                      message=self.explain(hours, cut))
        return ScheduleResult(schedules=[], message=tr(
            "لا يوجد جدول يحقق كل شروطك مع قواعد التسجيل معًا.",
            "No schedule meets all your conditions and the registration rules together."))

    def explain(self, hours, cut):
        target = self.hard.target_hours or self.soft.target_hours
        if not target or target == hours:
            return None
        available = sum(self.courses[c].credits for c in self.options)
        if target < hours:
            why = tr(f"الحد الأدنى للعبء الدراسي {ar_hours(MIN_HOURS)}",
                     f"the minimum load is {MIN_HOURS} hours")
        elif cut and hours == self.limit()[0]:
            why = cut
        elif hours == available:
            why = tr(f"المواد المتاحة لك بهذه الشروط مجموعها {ar_hours(available)} فقط",
                     f"the courses open to you under these conditions add up to {available} hours")
        else:
            why = tr("لا توجد تركيبة أكبر بلا تعارض ضمن المتطلبات وحد المواد الصعبة",
                     "no larger combination fits without a conflict, a missing requirement or "
                     "too many difficult courses")
        return tr(f"طلبت {ar_hours(target)}، وأفضل جدول ممكن {ar_hours(hours)}، لأن {why}.",
                  f"You asked for {target} hours. The best possible is {hours}, because {why}.")

    # --- Search ---

    def schedules(self, hours) -> list[list[Section]]:
        """The best three at this load: fewest broken preferences, then different courses."""
        best: list[tuple] = []  # (cost, 0 for the first of its course set, order, sections)
        for order, codes in enumerate(self.course_sets(hours)):
            if order >= MAX_SETS:
                break
            base = {("want", c) for c in self.preferred - set(codes)}
            floor = (len(base.union(*(self.unavoidable(c) for c in codes))),
                     sum(len(self.unavoidable(c)) for c in codes))
            if len(best) == 3 and (floor, 0, order) >= best[-1][:3]:
                if floor == (len(base), 0) and best[-1][:2] == ((0, 0), 0):
                    break
                continue
            for i, (cost, sections) in enumerate(self.assign(codes, base, floor)):
                best.append((cost, min(i, 1), order, sections))
            best.sort(key=lambda item: item[:3])
            del best[3:]
        return [
            sections for *_, sections in best
            if not check_schedule(sections, self.record, self.catalog, self.timetable,
                                  advisor_approved=hours > MAX_HOURS)
        ]

    def course_sets(self, hours):
        """Sets of courses with exactly these hours, the most useful courses first."""
        order, credits = self.order, [self.courses[c].credits for c in self.order]
        reachable = [{0} for _ in range(len(order) + 1)]
        for i in reversed(range(len(order))):
            reachable[i] = {v + credits[i] for v in reachable[i + 1]}
            if order[i] not in self.required:
                reachable[i] |= reachable[i + 1]
        done = self.passed | self.active

        def visit(i, left, hard_left, chosen):
            if left not in reachable[i]:
                return
            if i == len(order):
                codes = set(chosen)
                if (all(set(self.courses[c].corequisites) <= done | codes for c in chosen)
                        and not extra_electives(chosen, self.record, self.courses)):
                    yield tuple(chosen)
                return
            code = order[i]
            course = self.courses[code]
            hard = course.difficulty >= HARD
            skipped = set(course.corequisites) - done - set(chosen) - set(order[i + 1:])
            if course.credits <= left and hard_left >= hard and not skipped:
                yield from visit(i + 1, left - course.credits, hard_left - hard, chosen + [code])
            needed = any(code in self.courses[c].corequisites and code not in done
                         for c in chosen)
            if code not in self.required and not needed:
                yield from visit(i + 1, left, hard_left, chosen)

        yield from visit(0, hours, max_hard(self.record), [])

    def assign(self, codes, base, floor) -> list[tuple[tuple, list[Section]]]:
        """Up to three ways to choose one section per course, the best first."""
        order = sorted(codes, key=lambda c: (len(self.options[c]), c))
        found: list[tuple[tuple, list[Section]]] = []
        steps = 0

        def visit(i, broken, count, chosen):
            nonlocal steps
            steps += 1
            cost = (len(broken), count)
            if steps > MAX_STEPS or (len(found) == 3 and cost >= found[-1][0]):
                return
            if i == len(order):
                position = {c: n for n, c in enumerate(codes)}
                found.append((cost, sorted(chosen, key=lambda s: position[s.course_code])))
                found.sort(key=lambda item: item[0])
                del found[3:]
                return
            for keys, section in self.options[order[i]]:
                if not any(overlap(section, other) for other in chosen):
                    visit(i + 1, broken | keys, count + len(keys), chosen + [section])
                    if len(found) == 3 and found[-1][0] == floor:
                        return

        visit(0, frozenset(base), 0, [])
        return found

    # --- Explaining the result ---

    def present(self, sections, hours) -> Schedule:
        name = lambda code: f"«{self.courses[code].name}»"
        broken: dict = {}
        for s in sections:
            for key in _broken(s, self.soft, self.courses[s.course_code]):
                broken.setdefault(key, []).append(s.course_code)
        codes = [s.course_code for s in sections]
        met, unmet = [], []
        for key, text in wish_items(self.soft, self.catalog).items():
            if key == "hours":
                if self.soft.target_hours == hours:
                    met.append(text)
                else:
                    unmet.append(tr(f"{text}: الجدول {ar_hours(hours)}", f"{text}: this has {hours}"))
            elif key[0] == "want" and key[1] not in codes:
                item = self.eligible[key[1]]
                why = item.reason if not item.allowed else tr(
                    "لا تتسع ضمن الساعات والمواعيد", "it does not fit the hours and times")
                unmet.append(f"{text}: {why}")
            elif key in broken:
                stuck = [c for c in broken[key] if key in self.unavoidable(c)]
                if stuck and len(stuck) == len(broken[key]) and key != "easy" and key[0] != "avoid":
                    why = tr(f"كل شعب {listed(map(name, stuck))} المناسبة تخالف ذلك",
                             f"every suitable section of {listed(map(name, stuck))} goes against it")
                else:
                    why = tr(f"لزم أخذ {listed(map(name, broken[key]))} لإكمال الساعات بلا تعارض",
                             f"{listed(map(name, broken[key]))} was needed to reach the hours "
                             "without a conflict")
                unmet.append(f"{text}: {why}")
            else:
                met.append(text)
        conditions = [
            text for key, text in wish_items(self.hard, self.catalog).items()
            if key != "hours" or self.hard.target_hours == hours]
        waiting = [tr(f"{name(c)} مشروطة بنجاحك في {listed(map(name, self.eligible[c].waiting_on))}",
                      f"{name(c)} depends on passing {listed(map(name, self.eligible[c].waiting_on))}")
                   for c in codes if self.eligible[c].waiting_on]

        approval = hours > MAX_HOURS
        if probation(self.record):
            load = cite(5, "كحد أقصى")
        elif approval:
            load = cite(4, "إلا بموافقة")
        else:
            load = cite(4, "الحد الأعلى للعبء الدراسي للطالب غير")
        sources = [cite(3, "لا يجوز أن يقل" if hours >= MIN_HOURS else "المتوقع تخرجه"), load]
        sources += [self.eligible[c].source for c in codes if self.eligible[c].source]
        sources.append(cite(*SOURCES["R3"]))
        sources.append(cite(11, "أكثر من مادة واحدة" if probation(self.record)
                            else "أكثر من مادتين"))
        unique = {(s.article, s.quote): s for s in sources}
        return Schedule(
            sections=sections, total_hours=hours,
            reasons=[f"{name(c)}: {self.eligible[c].reason}" for c in codes],
            met_conditions=conditions, met_preferences=met, unmet_preferences=unmet,
            conditional_on=waiting,
            difficult_courses=sum(self.courses[c].difficulty >= HARD for c in codes),
            sources=sorted(unique.values(), key=lambda s: s.article),
            needs_advisor_approval=approval)

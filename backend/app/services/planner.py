"""Deterministic day-by-day study plan. No LLM here: the LLM only supplies the topic list (research.py),
so a plan is always complete, never skips days, and re-planning after an exam-date change is instant.

Shape of a plan from `start` to the day before the exam:
  learn phase (~85%)  - topics in subject round-robin order, sized by weight; every 7th day is a weekly
                        revision, every 14th a full mock test instead
  final phase (~15%)  - alternating subject revision and mock tests; the last day is light revision
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.enums import TaskType

MAX_PLAN_DAYS = 365
ESTIMATE_DAYS_AFTER_LAST_DATE = 60      # typical gap between application close and the exam
MIN_ESTIMATE_DAYS = 30


@dataclass
class Topic:
    name: str
    subject: str
    weight: int = 2                     # 1 light, 2 normal, 3 heavy
    subtopics: list[str] = field(default_factory=list)


@dataclass
class PlanEntry:
    plan_date: date
    topic: str
    task_type: TaskType
    description: str
    hours: float
    subject: str | None = None          # used to attach resources


def estimate_exam_date(notice_exam: date | None, last_date: date | None, today: date) -> tuple[date, bool]:
    """(exam date, is_estimated)."""
    if notice_exam and notice_exam > today:
        return notice_exam, False
    base = last_date if last_date and last_date > today else today
    est = base + timedelta(days=ESTIMATE_DAYS_AFTER_LAST_DATE if last_date and last_date > today else 90)
    return max(est, today + timedelta(days=MIN_ESTIMATE_DAYS)), True


def order_topics(topics: list[Topic]) -> list[Topic]:
    """Round-robin across subjects (keeps each subject's own order) so consecutive days vary."""
    by: dict[str, list[Topic]] = {}
    for t in topics:
        by.setdefault(t.subject, []).append(t)
    out: list[Topic] = []
    queues = list(by.values())
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def _h(x: float) -> float:
    return round(x * 4) / 4 or 0.25      # quarter hours, never zero


def _learn_desc(t: Topic, part: int, parts: int) -> str:
    focus = ", ".join(t.subtopics[:8]) if t.subtopics else t.name
    if parts > 1:
        # split the subtopics between the parts when there are enough of them
        if len(t.subtopics) >= parts:
            chunk = t.subtopics[(part - 1) * len(t.subtopics) // parts: part * len(t.subtopics) // parts]
            focus = ", ".join(chunk)
        return f"{t.subject}: {t.name} (part {part}/{parts}) - {focus}. Make short notes and solve practice questions."
    return f"{t.subject}: {t.name} - {focus}. Make short notes and solve practice questions."


def build_plan(topics: list[Topic], start: date, exam_date: date, daily_hours: float,
               *, exam_pattern: str | None = None, skip_topics: set[str] | None = None) -> list[PlanEntry]:
    end = exam_date - timedelta(days=1)                     # nothing new on exam day
    if end < start:
        end = start
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)][:MAX_PLAN_DAYS]
    n = len(days)
    topics = order_topics([t for t in topics if t.name not in (skip_topics or set())])
    subjects = list(dict.fromkeys(t.subject for t in topics)) or ["General"]
    mock_desc = ("Take a full-length timed mock test" + (f" ({exam_pattern[:160]})" if exam_pattern else "")
                 + ". Then review every wrong answer and note weak topics.")
    plan: list[PlanEntry] = []

    if not topics or n <= 3:
        # too little time (or nothing to learn): revise subjects and practise
        for i, d in enumerate(days):
            if i == n - 1 and n > 1:
                plan.append(PlanEntry(d, "Light revision", TaskType.revise,
                                      "Skim your notes and formulas only. Sleep early - exam tomorrow.", _h(min(daily_hours, 2))))
            elif i % 2 == 1:
                plan.append(PlanEntry(d, "Full mock test", TaskType.mock_test, mock_desc, _h(daily_hours), "Mock tests"))
            else:
                subj = subjects[(i // 2) % len(subjects)]
                plan.append(PlanEntry(d, f"Revise {subj}", TaskType.revise,
                                      f"Revise key concepts of {subj} and solve previous-year questions.", _h(daily_hours), subj))
        return plan

    final = max(2, round(n * 0.15))
    learn_days = days[: n - final]
    final_days = days[n - final:]

    # weekly revision / mock days inside the learn phase
    slots: list[date] = []
    weekly: dict[date, TaskType] = {}
    for i, d in enumerate(learn_days):
        if i % 7 == 6 and len(learn_days) >= 10:
            weekly[d] = TaskType.mock_test if i % 14 == 13 else TaskType.revise
        else:
            slots.append(d)

    units: list[tuple[Topic, int, int]] = []               # (topic, part, parts)
    for t in topics:
        w = max(1, min(3, int(t.weight or 2)))
        units += [(t, k, w) for k in range(1, w + 1)]
    # Too many units for the days: collapse weights to 1 unit per topic.
    if len(units) > 2 * max(1, len(slots)):
        units = [(t, 1, 1) for t in topics]

    by_day: dict[date, list[tuple[Topic, int, int]]] = {d: [] for d in slots}
    U, S = len(units), max(1, len(slots))
    if slots:
        if U <= S:
            for i, d in enumerate(slots):           # stretch: a unit may span several days
                by_day[d].append(units[i * U // S])
        else:
            for i, d in enumerate(slots):           # compress: several units per day
                by_day[d] = units[i * U // S:(i + 1) * U // S]

    since_review: list[str] = []
    for d in learn_days:
        if d in weekly:
            if weekly[d] == TaskType.mock_test:
                plan.append(PlanEntry(d, "Full mock test", TaskType.mock_test, mock_desc, _h(daily_hours), "Mock tests"))
            else:
                names = list(dict.fromkeys(since_review))[-10:] or subjects
                plan.append(PlanEntry(d, "Weekly revision", TaskType.revise,
                                      "Revise this week's topics: " + ", ".join(names)
                                      + ". Re-attempt questions you got wrong.", _h(daily_hours)))
                since_review = []
            continue
        items = by_day.get(d) or []
        prev = None
        merged: list[tuple[Topic, int, int]] = []
        for u in items:                      # the same unit stretched over consecutive days is one item per day
            if u != prev:
                merged.append(u)
            prev = u
        for t, part, parts in merged:
            # A unit stretched across several days shows "(continued)" after its first day.
            desc = _learn_desc(t, part, parts)
            cont = bool(plan) and plan[-1].task_type == TaskType.learn and \
                plan[-1].description.removeprefix("Continue - ") == desc
            plan.append(PlanEntry(d, t.name, TaskType.learn,
                                  ("Continue - " + desc) if cont else desc,
                                  _h(daily_hours / len(merged)), t.subject))
            since_review.append(t.name)

    for i, d in enumerate(final_days):
        if i == len(final_days) - 1:
            plan.append(PlanEntry(d, "Light revision", TaskType.revise,
                                  "Skim notes, formulas and your error log only. Keep documents and admit card ready.",
                                  _h(min(daily_hours, 2))))
        elif i % 2 == 0:
            plan.append(PlanEntry(d, "Full mock test", TaskType.mock_test, mock_desc, _h(daily_hours), "Mock tests"))
        else:
            subj = subjects[(i // 2) % len(subjects)]
            plan.append(PlanEntry(d, f"Revise {subj}", TaskType.revise,
                                  f"Final revision of {subj}: notes, formulas and previous-year questions.", _h(daily_hours), subj))
    return plan

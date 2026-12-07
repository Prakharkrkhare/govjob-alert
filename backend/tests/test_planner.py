from collections import Counter
from datetime import date, timedelta

from app.enums import TaskType
from app.services.planner import Topic, build_plan, estimate_exam_date, order_topics

T0 = date(2026, 11, 18)
TOPICS = [Topic(f"Q{i}", "Quant", 2, [f"q{i}a", f"q{i}b"]) for i in range(6)] + \
         [Topic(f"R{i}", "Reasoning", 3 if i == 0 else 1) for i in range(5)] + \
         [Topic(f"E{i}", "English", 2) for i in range(4)]


def test_every_day_until_exam_eve_is_planned():
    exam = T0 + timedelta(days=60)
    plan = build_plan(TOPICS, T0, exam, 3)
    days = sorted({e.plan_date for e in plan})
    assert days[0] == T0 and days[-1] == exam - timedelta(days=1)
    assert len(days) == 60                                  # no gaps
    assert plan[-1].topic == "Light revision"


def test_all_topics_covered_and_mocks_present():
    plan = build_plan(TOPICS, T0, T0 + timedelta(days=60), 2)
    learned = {e.topic for e in plan if e.task_type == TaskType.learn}
    assert learned == {t.name for t in TOPICS}
    kinds = Counter(e.task_type for e in plan)
    assert kinds[TaskType.mock_test] >= 4 and kinds[TaskType.revise] >= 5


def test_short_horizon_compresses_topics_into_days():
    plan = build_plan(TOPICS, T0, T0 + timedelta(days=10), 4)
    learned = {e.topic for e in plan if e.task_type == TaskType.learn}
    assert learned == {t.name for t in TOPICS}
    per_day = Counter(e.plan_date for e in plan)
    for d, c in per_day.items():
        hours = sum(e.hours for e in plan if e.plan_date == d)
        assert hours <= 4.25


def test_tiny_horizon_is_revision_only():
    plan = build_plan(TOPICS, T0, T0 + timedelta(days=2), 2)
    assert {e.task_type for e in plan} <= {TaskType.revise, TaskType.mock_test}
    assert len(plan) == 2


def test_long_stretch_marks_continuation():
    plan = build_plan([Topic("Only", "S", 1)], T0, T0 + timedelta(days=20), 2)
    learn = [e for e in plan if e.task_type == TaskType.learn]
    assert not learn[0].description.startswith("Continue") and learn[1].description.startswith("Continue")


def test_skip_topics():
    plan = build_plan(TOPICS, T0, T0 + timedelta(days=40), 2, skip_topics={"Q0", "Q1"})
    assert not {"Q0", "Q1"} & {e.topic for e in plan}


def test_round_robin_order():
    assert [t.subject for t in order_topics(TOPICS)][:3] == ["Quant", "Reasoning", "English"]


def test_estimate_exam_date():
    assert estimate_exam_date(date(2027, 2, 1), None, T0) == (date(2027, 2, 1), False)
    assert estimate_exam_date(None, date(2026, 12, 1), T0) == (date(2027, 1, 30), True)
    d, est = estimate_exam_date(date(2026, 1, 1), None, T0)     # past exam date ignored
    assert est and d == T0 + timedelta(days=90)

from datetime import date, datetime, timezone
from types import SimpleNamespace as NS

from app.enums import NoticeType
from app.services.baseline import BASELINE_CAP, is_available, select_digest
from app.services.notifier import make_batches
from app.services.runner import is_due

TODAY = date(2026, 10, 30)


def n(i=1, type=NoticeType.recruitment, last=None, opens=None):
    return NS(id=i, notice_type=type, last_date=last, application_open_date=opens)


def test_available_rules():
    assert is_available(n(last=date(2026, 10, 30)), TODAY)                     # last date today: still open
    assert is_available(n(last=date(2026, 12, 1)), TODAY)
    assert not is_available(n(last=date(2026, 10, 29)), TODAY)                 # closed yesterday
    assert is_available(n(opens=date(2026, 10, 1)), TODAY)                     # no last date, opened 29 days ago
    assert is_available(n(opens=date(2026, 9, 30)), TODAY)                     # exactly 30 days ago
    assert not is_available(n(opens=date(2026, 9, 29)), TODAY)                 # 31 days ago
    assert not is_available(n(), TODAY)                                        # no dates at all
    assert not is_available(n(type=NoticeType.result, last=date(2026, 12, 1)), TODAY)
    # a known last date wins over a recent open date
    assert not is_available(n(last=date(2026, 10, 1), opens=date(2026, 10, 25)), TODAY)


def test_digest_is_capped_most_recent_first():
    items = [n(i, last=date(2026, 12, 1), opens=date(2026, 10, 1 + i)) for i in range(25)]
    shown, more = select_digest(items, TODAY)
    assert len(shown) == BASELINE_CAP == 20 and more == 5
    assert shown[0].id == 24 and 4 not in {x.id for x in shown}


def test_make_batches():
    assert make_batches([1, 2, 3], digest=False) == [[1], [2], [3]]
    assert make_batches(list(range(35)), digest=True, chunk=15) == [list(range(15)), list(range(15, 30)), list(range(30, 35))]


def test_is_due_gate():
    ist = lambda h, d=30: datetime(2026, 10, d, h, 0, tzinfo=timezone.utc)   # tz irrelevant for the pure gate
    assert not is_due(ist(7), 8, None)
    assert is_due(ist(8), 8, None)
    assert is_due(ist(15), 8, date(2026, 10, 29))
    assert not is_due(ist(15), 8, date(2026, 10, 30))                          # already ran today

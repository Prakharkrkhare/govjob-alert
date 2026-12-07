from datetime import date

from app.services.dedup import dedup_hash, has_identity

D = date(2026, 3, 15)


def test_hash_ignores_case_punctuation_whitespace_and_url_noise():
    a = dedup_hash("State Bank of India", "Junior Associate", D, "https://sbi.gov.in/n/1?utm_source=x")
    b = dedup_hash("  state  bank of india. ", "JUNIOR-ASSOCIATE", D, "https://SBI.gov.in/n/1/")
    assert a == b


def test_hash_changes_with_each_component():
    base = dedup_hash("Org", "Post", D, "https://x.gov.in/n")
    assert base != dedup_hash("Org2", "Post", D, "https://x.gov.in/n")
    assert base != dedup_hash("Org", "Post2", D, "https://x.gov.in/n")
    assert base != dedup_hash("Org", "Post", date(2026, 3, 16), "https://x.gov.in/n")
    assert base != dedup_hash("Org", "Post", D, "https://x.gov.in/other")
    assert base != dedup_hash("Org", "Post", D, "https://x.gov.in/n", "result")


def test_nulls_are_stable_and_identity_check():
    assert dedup_hash("Org", None, None, None) == dedup_hash("Org", None, None, None)
    assert has_identity("Org", None) and has_identity(None, "Post")
    assert not has_identity(None, None) and not has_identity("  ", "-")

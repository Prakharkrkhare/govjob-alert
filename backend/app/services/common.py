FAILING_THRESHOLD = 3  # consecutive failed runs before a source is flagged


def clean_keywords(items: list[str] | None) -> list[str]:
    """Strip, lowercase, drop empties, de-duplicate (order preserved)."""
    seen: dict[str, None] = {}
    for k in items or []:
        k = (k or "").strip().lower()
        if k:
            seen.setdefault(k, None)
    return list(seen)

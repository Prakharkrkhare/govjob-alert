import hashlib
import re
import unicodedata
from datetime import date

from app.services.url_utils import normalize_url

_NON_WORD = re.compile(r"[\W_]+", re.U)


def norm_text(s: str | None) -> str:
    if not s:
        return ""
    return _NON_WORD.sub(" ", unicodedata.normalize("NFKC", s).casefold()).strip()


def norm_link(u: str | None) -> str:
    if not u:
        return ""
    try:
        return normalize_url(u)
    except ValueError:
        return u.strip()


def has_identity(organization: str | None, designation: str | None) -> bool:
    """Without an organization or a post there is nothing to dedup on (all such notices would collide)."""
    return bool(norm_text(organization) or norm_text(designation))


def dedup_hash(organization: str | None, designation: str | None, last_date: date | None,
               notice_link: str | None, notice_type: str | None = None) -> str:
    """sha256 of normalized organization + designation + last_date + notice_link (+ notice_type, so that a
    'result' and a 'recruitment' notice sharing the same fields can never swallow each other)."""
    parts = [norm_text(organization), norm_text(designation),
             last_date.isoformat() if last_date else "", norm_link(notice_link), notice_type or "recruitment"]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

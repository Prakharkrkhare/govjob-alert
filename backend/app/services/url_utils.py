import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.enums import SourceType

_TRACKING = re.compile(r"^(utm_.+|fbclid|gclid|mc_cid|mc_eid)$", re.I)
_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://")


def normalize_url(raw: str) -> str:
    """Canonical form used for the UNIQUE constraint. Raises ValueError if not a usable http(s) URL."""
    s = (raw or "").strip().strip("<>\"'")
    if not s:
        raise ValueError("empty URL")
    if re.search(r"\s", s):
        raise ValueError("URL contains whitespace")
    if not _SCHEME.match(s):
        s = "https://" + s
    parts = urlsplit(s)
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("only http/https URLs are supported")
    host = (parts.hostname or "").lower()
    if not host or "." not in host:
        raise ValueError("invalid host")
    netloc = host
    if parts.port and parts.port not in (80, 443):
        netloc += f":{parts.port}"
    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/")
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                       if not _TRACKING.match(k)])
    return urlunsplit((parts.scheme.lower(), netloc, path, query, ""))


def detect_source_type(url: str) -> SourceType:
    parts = urlsplit(url if _SCHEME.match(url) else "https://" + url)
    if (parts.hostname or "").lower() in _YT_HOSTS:
        return SourceType.youtube
    if parts.path.lower().endswith(".pdf"):
        return SourceType.pdf
    return SourceType.webpage


def default_label(url: str) -> str:
    host = urlsplit(url).hostname or url
    return host.removeprefix("www.")

"""Bulk import: parse pasted lines / CSV, then insert atomically with ON CONFLICT DO NOTHING.

Accepted formats (pasted text and CSV share one parser):
  * one URL per line
  * positional columns:  url, label, keywords   (keywords separated by ';' or '|')
  * CSV with a header row containing "url" (optional "label", "keywords"; extra columns ignored,
    so the file produced by GET /api/sources/export.csv can be re-imported)
  * blank lines and lines starting with '#' are ignored
"""
import csv
import io
import re
from dataclasses import dataclass, field

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Source
from app.schemas import BulkImportResult, InvalidRow
from app.services.common import clean_keywords
from app.services.url_utils import default_label, detect_source_type, normalize_url

_CHUNK = 500


@dataclass
class ParsedRow:
    line: int
    raw: str
    url: str | None = None
    label: str | None = None
    keywords: list[str] = field(default_factory=list)
    error: str | None = None


def parse_bulk(text: str) -> list[ParsedRow]:
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), skipinitialspace=True)
    cols: dict[str, int | None] = {"url": 0, "label": 1, "keywords": 2}
    first = True
    out: list[ParsedRow] = []

    for row in reader:
        cells = [c.strip() for c in row]
        if not any(cells) or cells[0].startswith("#"):
            continue
        if first:
            first = False
            names = [c.lower() for c in cells]
            if "url" in names:
                cols = {k: (names.index(k) if k in names else None) for k in ("url", "label", "keywords")}
                continue

        def get(key: str) -> str:
            i = cols[key]
            return cells[i] if i is not None and i < len(cells) else ""

        pr = ParsedRow(line=reader.line_num, raw=",".join(cells))
        try:
            pr.url = normalize_url(get("url"))
            pr.label = get("label") or None
            pr.keywords = clean_keywords(re.split(r"[;|]", get("keywords")))
        except ValueError as e:
            pr.error = str(e)
        out.append(pr)
    return out


async def bulk_import(session: AsyncSession, rows: list[ParsedRow], send_initial: bool = True) -> BulkImportResult:
    invalid = [InvalidRow(line=r.line, value=r.raw, reason=r.error or "invalid") for r in rows if r.error]

    unique: dict[str, ParsedRow] = {}
    skipped_urls: list[str] = []
    for r in rows:
        if r.error or r.url is None:
            continue
        if r.url in unique:
            skipped_urls.append(r.url)  # duplicate inside the same batch
        else:
            unique[r.url] = r

    values = [
        {
            "url": u,
            "label": r.label or default_label(u),
            "type": detect_source_type(u),
            "keywords": r.keywords,
            "active": True,
            "consecutive_failures": 0,
            "baseline_done": False,
            "baseline_silent": not send_initial,
        }
        for u, r in unique.items()
    ]

    added_urls: set[str] = set()
    for i in range(0, len(values), _CHUNK):
        stmt = (
            pg_insert(Source)
            .values(values[i:i + _CHUNK])
            .on_conflict_do_nothing(index_elements=["url"])
            .returning(Source.url)
        )
        added_urls.update((await session.execute(stmt)).scalars().all())
    await session.commit()

    skipped_urls += [u for u in unique if u not in added_urls]
    return BulkImportResult(
        added=len(added_urls), skipped=len(skipped_urls), invalid=len(invalid),
        added_urls=[u for u in unique if u in added_urls],
        skipped_urls=skipped_urls, invalid_rows=invalid,
    )

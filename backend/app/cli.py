"""Console tools.

  python -m app.cli fetch   <url>                       # what the fetcher sees (no LLM)
  python -m app.cli extract <url> [<url> ...]           # fetch + LLM extraction, printed
  python -m app.cli extract --source-id 3 --source-id 4
  python -m app.cli extract --all-active --limit 20
  python -m app.cli jobs                                # run queued study-plan jobs now
"""
import argparse
import asyncio
import json
import sys

from app.config import get_config
from app.llm import LLMError, get_llm
from app.services.common import clean_keywords
from app.services.fetcher import FetchError, Fetcher
from app.services.pipeline import CheckResult, SourceInput, check_many
from app.services.url_utils import detect_source_type, normalize_url


def _v(x) -> str:
    return "Not mentioned" if x is None else str(x)


def print_result(r: CheckResult) -> None:
    tag = "SKIP" if r.status is None else r.status.value.upper()
    meta = f"{r.type.value}, {r.method or '-'}, {r.text_chars:,} chars, llm={'yes' if r.llm_called else 'no'}, {r.elapsed_seconds}s"
    print(f"\n[{tag}] {r.url}  ({meta})")
    if r.skipped_reason:
        print(f"   skipped: {r.skipped_reason}")
    if r.error:
        print(f"   error: {r.error}")
    for w in r.warnings:
        print(f"   warning: {w}")
    if r.filtered_out:
        print(f"   {r.filtered_out} notice(s) dropped by keyword filter")
    for i, n in enumerate(r.notices, 1):
        rows = [
            ("Type", n.notice_type.value), ("Organization", n.organization), ("Region", n.region),
            ("Post", n.designation),
            ("Vacancies", n.vacancies), ("Opens", n.application_open_date), ("Last date", n.last_date),
            ("Exam date", n.exam_date), ("Apply link", n.application_link),
            ("Notice link", n.notice_link), ("Notification PDF", n.notification_pdf_url),
        ]
        print(f"   --- notice {i} ---")
        for k, val in rows:
            print(f"   {k:<17}: {_v(val)}")
        print(f"   {'Source link':<17}: {r.url}")


async def _db_sources(ids: list[int], all_active: bool, limit: int | None) -> list[SourceInput]:
    from sqlalchemy import select
    from app.db import SessionLocal
    from app.models import Source

    stmt = select(Source).order_by(Source.id)
    if ids:
        stmt = stmt.where(Source.id.in_(ids))
    elif all_active:
        stmt = stmt.where(Source.active.is_(True))
    if limit:
        stmt = stmt.limit(limit)
    async with SessionLocal() as s:
        return [SourceInput.from_orm(x) for x in (await s.scalars(stmt)).all()]


async def cmd_extract(args) -> int:
    cfg = get_config()
    kw = clean_keywords((args.keywords or "").split(","))
    inputs: list[SourceInput] = []
    for u in args.urls:
        try:
            nu = normalize_url(u)
        except ValueError as e:
            print(f"[INVALID] {u}: {e}")
            continue
        inputs.append(SourceInput(url=nu, type=detect_source_type(nu), keywords=kw))
    if args.source_id or args.all_active:
        inputs += await _db_sources(args.source_id or [], args.all_active, args.limit)
    if not inputs:
        print("Nothing to do: pass URLs, --source-id or --all-active")
        return 2

    try:
        llm = get_llm(args.provider)
    except LLMError as e:
        print(f"LLM not configured: {e}")
        return 2

    async with llm, Fetcher.from_config() as fetcher:
        results = await check_many(
            inputs, fetcher, llm, concurrency=args.concurrency or cfg.fetch_concurrency,
            llm_concurrency=cfg.llm_concurrency, force=args.force, max_chars=cfg.max_content_chars,
            on_result=None if args.json else print_result,
        )

    if args.json:
        print(json.dumps([r.model_dump(mode="json") for r in results], indent=2, ensure_ascii=False))
    else:
        by = {}
        for r in results:
            k = "skipped" if r.status is None else r.status.value
            by[k] = by.get(k, 0) + 1
        print(f"\nDone: {len(results)} source(s) {by}; "
              f"{sum(len(r.notices) for r in results)} notice(s); "
              f"{sum(r.llm_called for r in results)} LLM call(s)")
    return 0


async def cmd_fetch(args) -> int:
    url = normalize_url(args.url)
    async with Fetcher.from_config() as f:
        try:
            c = await (f.fetch_youtube(url) if detect_source_type(url).value == "youtube" else f.fetch(url))
        except FetchError as e:
            print(f"FETCH FAILED: {e}")
            return 1
    print(f"kind={c.kind} method={c.method} chars={len(c.text):,} links={len(c.links)} hash={c.content_hash[:12]}")
    print(f"title={c.title!r} final_url={c.final_url}")
    print(f"\n--- first {args.chars} chars ---\n{c.text[:args.chars]}")
    print(f"\n--- first {args.links} links ---")
    for t, h in c.links[:args.links]:
        print(f"{t[:60] or '(no text)':<60} | {h}")
    return 0


async def cmd_telegram_chat(args) -> int:
    """Find your Telegram chat id (after pressing Start in your bot) and optionally save it to settings."""
    import httpx
    token = get_config().telegram_bot_token
    if not token:
        print("TELEGRAM_BOT_TOKEN is not set in .env")
        return 2
    async with httpx.AsyncClient(timeout=20) as c:
        try:
            data = (await c.get(f"https://api.telegram.org/bot{token}/getUpdates")).json()
        except Exception as e:   # never print the request URL: it contains the token
            print(f"Could not reach Telegram ({type(e).__name__})")
            return 1
    if not data.get("ok"):
        print(f"Telegram refused the request: {data.get('description')}")
        return 1
    chats: dict[int, str] = {}
    for u in data.get("result", []):
        chat = (u.get("message") or u.get("my_chat_member") or u.get("channel_post") or {}).get("chat")
        if chat and chat.get("type") == "private":
            chats[chat["id"]] = " ".join(filter(None, [chat.get("first_name"), chat.get("last_name"), f"@{chat['username']}" if chat.get("username") else None]))
    if not chats:
        print("No messages found. Open your bot in Telegram, press Start (or send 'hi'), then run this again.\n"
              "(Telegram only keeps unread updates for 24 hours.)")
        return 1
    for cid, name in chats.items():
        print(f"chat id {cid}  ({name})")
    if args.save:
        if len(chats) != 1:
            print("More than one chat found - save the right one with: PATCH /api/settings {\"notify_telegram\": \"<id>\"}")
            return 1
        from app.db import SessionLocal
        from app.services.settings_store import get_or_create_settings
        async with SessionLocal() as s:
            st = await get_or_create_settings(s)
            st.notify_telegram = str(next(iter(chats)))
            await s.commit()
        print("saved to settings (notify_telegram)")
    return 0


async def cmd_jobs(args) -> int:
    """Run queued study-plan jobs now (the hourly cron does this too)."""
    from app.db import SessionLocal
    from app.services.jobs import process_jobs
    s = await process_jobs(SessionLocal, max_jobs=args.max)
    print(f"jobs: {s.done} done, {s.retried} will retry, {s.failed} failed")
    for e in s.errors:
        print(f"  {e}")
    return 1 if s.failed else 0


async def cmd_due(args) -> int:
    """Exit 0 if the daily check is due now (used by the GitHub Actions workflow to decide whether to install
    the browser for the Playwright fallback), 1 if not."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    from sqlalchemy import func, select
    from app.db import SessionLocal, engine
    from app.models import RunLog
    from app.services.runner import is_due
    from app.services.settings_store import get_or_create_settings
    tz = ZoneInfo(get_config().timezone)
    try:
        async with SessionLocal() as s:
            st = await get_or_create_settings(s)
            last = await s.scalar(select(func.max(RunLog.finished_at)))
    finally:
        await engine.dispose()
    due = is_due(datetime.now(timezone.utc).astimezone(tz), st.check_hour, last.astimezone(tz).date() if last else None)
    print(f"daily check {'DUE' if due else 'not due'} (check_hour={st.check_hour} {get_config().timezone})")
    return 0 if due else 1


def main() -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("extract", help="fetch + extract notices and print them")
    e.add_argument("urls", nargs="*")
    e.add_argument("--source-id", type=int, action="append")
    e.add_argument("--all-active", action="store_true")
    e.add_argument("--limit", type=int)
    e.add_argument("--keywords", help="comma-separated filter for ad-hoc URLs")
    e.add_argument("--force", action="store_true", help="ignore the stored content hash")
    e.add_argument("--json", action="store_true", help="print raw JSON instead of the readable view")
    e.add_argument("--provider", choices=["gemini", "groq"])
    e.add_argument("--concurrency", type=int)

    f = sub.add_parser("fetch", help="show what the fetcher extracts from a URL (no LLM)")
    f.add_argument("url")
    f.add_argument("--chars", type=int, default=1500)
    f.add_argument("--links", type=int, default=20)

    t = sub.add_parser("telegram-chat", help="find your Telegram chat id (press Start in your bot first)")
    t.add_argument("--save", action="store_true", help="store it in settings.notify_telegram")

    sub.add_parser("due", help="exit 0 if the daily check is due now, else 1")

    j = sub.add_parser("jobs", help="run queued study-plan jobs (research / re-plan)")
    j.add_argument("--max", type=int, default=20)

    args = p.parse_args()
    return asyncio.run({"extract": cmd_extract, "fetch": cmd_fetch, "telegram-chat": cmd_telegram_chat,
                        "jobs": cmd_jobs, "due": cmd_due}[args.cmd](args))


if __name__ == "__main__":
    sys.exit(main())

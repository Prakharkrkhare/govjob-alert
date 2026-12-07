from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import require_auth
from app.notify import NotifyError, get_email_sender, get_telegram_sender
from app.services.messages import DigestMeta, NoticeView, build_email, format_telegram_messages
from app.services.settings_store import get_or_create_settings

router = APIRouter(prefix="/notifications", tags=["notifications"], dependencies=[Depends(require_auth)])


class TestRequest(BaseModel):
    channel: Literal["email", "telegram"]


def _sample() -> NoticeView:
    return NoticeView(
        organization="Sample Organization (TEST MESSAGE)", region="Sample State", designation="Sample Post",
        vacancies=100, opens=date.today(), last_date=date.today() + timedelta(days=30),
        apply_link="https://example.com/apply", source_link="https://example.com/notice",
    )


@router.post("/test")
async def send_test(body: TestRequest, session: AsyncSession = Depends(get_session)) -> dict:
    """Send a clearly-labelled sample alert to one channel."""
    st = await get_or_create_settings(session)

    if body.channel == "telegram":
        if not st.notify_telegram:
            raise HTTPException(400, "Set notify_telegram first (python -m app.cli telegram-chat --save)")
        try:
            sender = get_telegram_sender()
        except NotifyError as e:
            raise HTTPException(503, str(e))
        try:
            msg = format_telegram_messages([_sample()], DigestMeta("new"), sender.max_len)[0]
            await sender.send_text(st.notify_telegram, "<b>[TEST]</b>\n" + msg)
        except NotifyError as e:
            raise HTTPException(502, str(e))
        finally:
            await sender.aclose()
        return {"ok": True, "sent_to": st.notify_telegram}

    if not st.notify_email:
        raise HTTPException(400, "Set notify_email first (PATCH /api/settings)")
    try:
        email = get_email_sender()
    except NotifyError as e:
        raise HTTPException(503, str(e))
    subject, text, html = build_email([_sample()])
    try:
        await email.send(st.notify_email, "[TEST] " + subject, text, html)
    except NotifyError as e:
        raise HTTPException(502, str(e))
    finally:
        await email.aclose()
    return {"ok": True, "sent_to": st.notify_email}

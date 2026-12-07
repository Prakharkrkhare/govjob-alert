import hmac
from datetime import datetime, timedelta, timezone

import jwt

from app.config import get_config


def verify_password(password: str) -> bool:
    return hmac.compare_digest(password.encode(), get_config().app_password.encode())


def create_token() -> str:
    cfg = get_config()
    exp = datetime.now(timezone.utc) + timedelta(hours=cfg.jwt_expire_hours)
    return jwt.encode({"sub": "owner", "exp": exp}, cfg.jwt_secret, algorithm="HS256")


def token_is_valid(token: str) -> bool:
    try:
        jwt.decode(token, get_config().jwt_secret, algorithms=["HS256"])
        return True
    except jwt.PyJWTError:
        return False

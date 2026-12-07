from fastapi import APIRouter, Depends, HTTPException, status

from app.deps import require_auth
from app.schemas import LoginRequest, TokenResponse
from app.security import create_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest) -> TokenResponse:
    if not verify_password(body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong password")
    return TokenResponse(access_token=create_token())


@router.get("/me", dependencies=[Depends(require_auth)])
async def me() -> dict:
    return {"ok": True}

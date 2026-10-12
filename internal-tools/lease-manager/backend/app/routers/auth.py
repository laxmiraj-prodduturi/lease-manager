import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from app.config import is_production, settings, signup_allowed
from app.dependencies import get_current_owner_id
from app.services import auth, db, email, password_reset, rate_limit

log = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH = 10

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignupRequest(BaseModel):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)
    name: str = Field(min_length=1, max_length=120)

    @field_validator("email", "name")
    @classmethod
    def _trim(cls, value: str) -> str:
        return value.strip()


class LoginRequest(BaseModel):
    email: str
    password: str


class ForgotPasswordRequest(BaseModel):
    email: str = Field(max_length=254)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=200)


class OwnerProfile(BaseModel):
    owner_id: str
    email: str
    name: str


def _set_session_cookie(response: Response, owner_id: str) -> None:
    token = auth.create_access_token(owner_id)
    response.set_cookie(
        key=auth.COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )


@router.post("/signup", response_model=OwnerProfile)
async def signup(payload: SignupRequest, request: Request, response: Response):
    rate_limit.SIGNUP.hit(rate_limit.client_ip(request))
    if not signup_allowed(payload.email):
        raise HTTPException(status_code=403, detail="Sign-up is by invitation only. Ask the owner for access.")
    if await db.get_owner_by_email(payload.email):
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    owner = await db.create_owner(payload.email, auth.hash_password(payload.password), payload.name)
    # Empty template so Settings never 404s for a brand-new owner; the
    # lease_pipeline rework (Milestone 4) falls back to sane code-level
    # defaults for anything an owner hasn't filled in yet.
    await db.upsert_standard_template(owner["owner_id"], {})
    _set_session_cookie(response, owner["owner_id"])
    return OwnerProfile(owner_id=owner["owner_id"], email=owner["email"], name=owner["name"])


@router.post("/login", response_model=OwnerProfile)
async def login(payload: LoginRequest, request: Request, response: Response):
    # Per address and per account, so neither one IP trying many accounts nor
    # many IPs trying one account gets unlimited guesses.
    rate_limit.LOGIN.hit(f"ip:{rate_limit.client_ip(request)}")
    rate_limit.LOGIN.hit(f"email:{payload.email.strip().lower()}")
    owner = await db.get_owner_by_email(payload.email)
    if owner is None or not auth.verify_password(payload.password, owner["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    _set_session_cookie(response, owner["owner_id"])
    return OwnerProfile(owner_id=owner["owner_id"], email=owner["email"], name=owner["name"])


@router.post("/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest, request: Request):
    # The same answer whether or not the account exists, so this can't be
    # used to find out who has one.
    rate_limit.PASSWORD_RESET.hit(f"ip:{rate_limit.client_ip(request)}")
    rate_limit.PASSWORD_RESET.hit(f"email:{payload.email.strip().lower()}")
    sent = {"status": "sent"}
    owner = await db.get_owner_by_email(payload.email.strip())
    if owner is None:
        return sent
    token = await password_reset.create(owner["owner_id"])
    link = f"{settings.cors_origin.rstrip('/')}/?reset={token}"
    body = (
        f"Hi {owner['name']},\n\n"
        "Someone asked to reset the password for your Lease Manager account. "
        "To choose a new password, open this link within the next hour:\n\n"
        f"{link}\n\n"
        "If you didn't ask for this, ignore this email; your password stays the same.\n"
    )
    try:
        await email.send_account_email(owner["email"], "Reset your Lease Manager password", body)
    except email.EmailUnavailable as e:
        log.warning("Password reset email not sent: %s", e)
        if not is_production():
            # Without SES in development, the link is only in the server log.
            log.warning("Password reset link for %s: %s", owner["email"], link)
    return sent


@router.post("/reset-password", response_model=OwnerProfile)
async def reset_password(payload: ResetPasswordRequest, request: Request, response: Response):
    rate_limit.PASSWORD_RESET.hit(f"ip:{rate_limit.client_ip(request)}")
    owner_id = await password_reset.redeem(payload.token, auth.hash_password(payload.password))
    if owner_id is None:
        raise HTTPException(
            status_code=400, detail="This reset link has expired or was already used. Ask for a new one."
        )
    owner = await db.get_owner_by_id(owner_id)
    _set_session_cookie(response, owner_id)
    return OwnerProfile(owner_id=owner_id, email=owner["email"], name=owner["name"])


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return {"status": "logged_out"}


@router.get("/me", response_model=OwnerProfile)
async def me(owner_id: str = Depends(get_current_owner_id)):
    owner = await db.get_owner_by_id(owner_id)
    if owner is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return OwnerProfile(owner_id=owner["owner_id"], email=owner["email"], name=owner["name"])

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from app.config import settings, signup_allowed
from app.dependencies import get_current_owner_id
from app.services import auth, db, rate_limit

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

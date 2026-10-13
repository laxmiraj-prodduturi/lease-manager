"""Public endpoint behind the home page's "Request early access" form.
No login: anyone can ask. Rate limited, with a honeypot field for bots.
"""
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, field_validator

from app.services import access_requests, rate_limit

router = APIRouter(prefix="/api/access-requests", tags=["access-requests"])


class AccessRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    phone: str = Field(default="", max_length=40)
    homes: Literal[access_requests.HOME_COUNTS]  # type: ignore[valid-type]
    location: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=1000)
    # Hidden on the form. People leave it empty; form-filling bots don't.
    website: str = Field(default="", max_length=200)

    @field_validator("name", "email", "phone", "location", "note")
    @classmethod
    def _trim(cls, value: str) -> str:
        return value.strip()


@router.post("")
async def request_access(payload: AccessRequest, request: Request):
    ip = rate_limit.client_ip(request)
    rate_limit.ACCESS_REQUESTS.hit(f"ip:{ip}")
    rate_limit.ACCESS_REQUESTS.hit(f"email:{payload.email.lower()}")
    if payload.website:
        # Looks like success, so the bot moves on; nothing is saved or sent.
        return {"status": "received"}
    await access_requests.submit(payload.model_dump(exclude={"website"}), ip)
    return {"status": "received"}

"""A small in-memory sliding-window rate limiter.

Per process, which is what a single-instance deploy needs: it stops a
password-guessing loop on login and a runaway loop spending model credits
through the assistant. With several instances, each enforces its own
window - acceptable at this size; move it to Redis if that ever matters.
"""
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from app.config import settings


class Limit:
    def __init__(self, name: str, max_calls: int, window_seconds: int, message: str):
        self.name = name
        self.max_calls = max_calls
        self.window = window_seconds
        self.message = message
        self._calls: dict[str, deque] = defaultdict(deque)

    def hit(self, key: str) -> None:
        """Counts one call for `key`, or raises 429 if it's over the limit."""
        now = time.monotonic()
        calls = self._calls[key]
        while calls and now - calls[0] >= self.window:
            calls.popleft()
        if len(calls) >= self.max_calls:
            retry = int(self.window - (now - calls[0])) + 1
            raise HTTPException(status_code=429, detail=self.message, headers={"Retry-After": str(retry)})
        calls.append(now)

    def reset(self) -> None:
        self._calls.clear()


def client_ip(request: Request) -> str:
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


LOGIN = Limit("login", 10, 15 * 60, "Too many login attempts. Wait a few minutes and try again.")
SIGNUP = Limit("signup", 5, 60 * 60, "Too many sign-up attempts from here. Try again later.")
PASSWORD_RESET = Limit("password_reset", 5, 60 * 60, "Too many password reset requests. Try again later.")
ACCESS_REQUESTS = Limit("access_requests", 5, 60 * 60, "Thanks, we already have your request. Try again later if something changed.")
ASSISTANT = Limit("assistant", 40, 10 * 60, "That's a lot of messages in a short time - give it a few minutes.")
UPLOADS = Limit("uploads", 40, 10 * 60, "Too many uploads in a short time - give it a few minutes.")

ALL = (LOGIN, SIGNUP, PASSWORD_RESET, ACCESS_REQUESTS, ASSISTANT, UPLOADS)

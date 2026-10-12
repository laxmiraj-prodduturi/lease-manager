"""Refuses to start with settings that would be unsafe to serve with.

Run from the app's lifespan, so a misconfigured deploy fails at boot with a
clear message instead of serving forgeable sessions or insecure cookies.
"""
import logging

from app.config import is_production, settings

log = logging.getLogger(__name__)

MIN_SECRET_LENGTH = 32


class UnsafeConfiguration(RuntimeError):
    pass


def problems() -> list[str]:
    """Settings that must be fixed before the app may start."""
    found = []
    if len(settings.jwt_secret) < MIN_SECRET_LENGTH:
        found.append(
            f"JWT_SECRET must be at least {MIN_SECRET_LENGTH} characters - with a short or empty secret anyone "
            "can forge a login. Generate one with: python -c 'import secrets; print(secrets.token_hex(32))'"
        )
    if is_production():
        if not settings.cookie_secure:
            found.append("COOKIE_SECURE must be true in production, or session cookies travel over plain HTTP.")
        if "127.0.0.1" in settings.cors_origin or "localhost" in settings.cors_origin:
            found.append("CORS_ORIGIN must be the app's real https:// address in production.")
    return found


def warnings() -> list[str]:
    """Settings worth knowing about, that don't stop the app."""
    found = []
    if is_production():
        if settings.signwell_test_mode:
            found.append("SIGNWELL_TEST_MODE is on: leases sent for signature are not legally binding.")
        if not settings.signup_allowlist.strip():
            found.append("SIGNUP_ALLOWLIST is empty: nobody can create an account.")
        if not settings.ses_sender_email:
            found.append("SES_SENDER_EMAIL is empty: reminder emails can't be sent.")
    if not settings.s3_bucket_name:
        found.append("S3_BUCKET_NAME is empty: documents can't be uploaded or stored.")
    return found


def check() -> None:
    for message in warnings():
        log.warning(message)
    found = problems()
    if found:
        raise UnsafeConfiguration("Refusing to start:\n- " + "\n- ".join(found))

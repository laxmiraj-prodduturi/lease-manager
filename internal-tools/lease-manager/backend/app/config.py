from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # S3 (or any S3-compatible endpoint: R2, MinIO, B2) for signed leases
    # and uploaded documents. Leave s3_endpoint_url empty for AWS. Keys are
    # optional - without them boto3 falls back to its normal credential
    # chain, so a deployed instance can use an IAM role instead.
    s3_bucket_name: str = ""
    s3_region: str = "us-west-2"
    s3_endpoint_url: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    cors_origin: str = "http://127.0.0.1:5180"

    # In production the API also serves the built frontend (frontend/dist),
    # so both share one origin. Empty in development, where Vite serves it.
    frontend_dist: str = ""

    openai_api_key: str = ""

    # LiteLLM model ids for the chat assistant (app/agents). The supervisor
    # plans and talks to the owner; specialists run one domain's tools.
    # The small model is enough for both: every write still goes through
    # the server's checks and an approval card.
    agent_supervisor_model: str = "openai/gpt-4o-mini"
    agent_specialist_model: str = "openai/gpt-4o-mini"
    # Reads uploaded documents (app/services/documents.py): leases and
    # policies, including what's typed into forms and scanned pages. The
    # larger model, because tested on real filled-in leases it read the
    # tenants reliably where the small one sometimes didn't.
    document_model: str = "openai/gpt-4o"

    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "lease_manager"

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 20160  # 14 days

    cookie_secure: bool = False

    # "production" turns the startup checks in app/startup_checks.py strict:
    # secure cookies, a real CORS origin, and invite-only signup.
    app_env: str = "development"
    # Comma-separated emails allowed to create an account. Empty means open
    # signup in development and closed signup in production.
    signup_allowlist: str = ""
    # Behind a load balancer/proxy, the client's IP is in X-Forwarded-For;
    # only trust it when there is such a proxy, or anyone can spoof it.
    trust_proxy_headers: bool = False

    # SignWell e-signature. Without a key the send-for-signature flow is
    # simply unavailable (the API refuses with a clear message) rather than
    # half-working. test_mode defaults ON: SignWell test documents are free
    # and explicitly NOT legally binding, so an accidental send during
    # development can never produce something a tenant could be held to.
    # Flip SIGNWELL_TEST_MODE=false only when you mean to send real leases.
    signwell_api_key: str = ""
    signwell_test_mode: bool = True

    # Server-side key for app/services/places.py's address lookup - used
    # live by the chat agent's lookup_address tool (Add Property flow) and
    # by the one-time backend/scripts/backfill_property_addresses.py.
    google_places_api_key: str = ""

    # Reminders (app/services/reminders.py) count days on this calendar, so
    # "30 days before" means the owner's days, not UTC's.
    reminder_timezone: str = "America/Los_Angeles"

    # Email via AWS SES, for reminders sent from the chat. Without a verified
    # sender address, sending is unavailable (the tool says so) and reminders
    # still work in the app and the chat.
    ses_sender_email: str = ""
    ses_region: str = ""

    # Where "Request early access" submissions from the home page are
    # emailed. Empty means they're only saved (access_requests in Mongo).
    access_request_notify_email: str = ""

    class Config:
        env_file = ".env"


settings = Settings()


def is_production() -> bool:
    return settings.app_env.strip().lower() == "production"


def signup_allowed(email: str) -> bool:
    allow = {e.strip().lower() for e in settings.signup_allowlist.split(",") if e.strip()}
    if allow:
        return email.strip().lower() in allow
    return not is_production()

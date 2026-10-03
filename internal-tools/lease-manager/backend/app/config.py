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

    openai_api_key: str = ""

    # LiteLLM model ids for the chat assistant (app/agents). The supervisor
    # plans and talks to the owner; specialists run one domain's tools.
    # Both default to the model the existing flows were tuned against.
    agent_supervisor_model: str = "openai/gpt-4o"
    agent_specialist_model: str = "openai/gpt-4o"

    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "lease_manager"

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 20160  # 14 days

    cookie_secure: bool = False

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

    class Config:
        env_file = ".env"


settings = Settings()

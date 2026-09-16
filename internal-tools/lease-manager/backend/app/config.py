from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    google_service_account_file: str = "./service-account.json"
    properties_spreadsheet_id: str = ""
    tenants_leases_spreadsheet_id: str = ""
    gcs_bucket_name: str = ""
    cors_origin: str = "http://localhost:5173"
    openai_api_key: str = ""

    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "lease_manager"

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 20160  # 14 days

    cookie_secure: bool = False

    # Server-side key for app/services/places.py's address lookup - used
    # live by the chat agent's lookup_address tool (Add Property flow) and
    # by the one-time backend/scripts/backfill_property_addresses.py.
    google_places_api_key: str = ""

    class Config:
        env_file = ".env"


settings = Settings()

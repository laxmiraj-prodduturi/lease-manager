from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    google_service_account_file: str = "./service-account.json"
    properties_spreadsheet_id: str = ""
    tenants_leases_spreadsheet_id: str = ""
    gcs_bucket_name: str = ""
    lease_template_path: str = "./templates/lease_template.docx"
    cors_origin: str = "http://localhost:5173"
    openai_api_key: str = ""

    class Config:
        env_file = ".env"


settings = Settings()

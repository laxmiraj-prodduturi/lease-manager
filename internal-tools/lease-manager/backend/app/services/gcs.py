from functools import lru_cache

from google.cloud import storage

from app.config import settings


@lru_cache
def _client() -> storage.Client:
    return storage.Client.from_service_account_json(settings.google_service_account_file)


def upload_signed_lease(property_id: str, tenant_id: str, filename: str, content: bytes) -> str:
    """Uploads a signed lease PDF under a property/tenant folder and returns its GCS path."""
    bucket = _client().bucket(settings.gcs_bucket_name)
    blob_path = f"{property_id}/{tenant_id}/{filename}"
    blob = bucket.blob(blob_path)
    blob.upload_from_string(content, content_type="application/pdf")
    return f"gs://{settings.gcs_bucket_name}/{blob_path}"


def signed_download_url(gcs_path: str, expires_in_seconds: int = 3600) -> str:
    """Turns a gs://bucket/path reference into a time-limited signed HTTPS URL."""
    _, _, rest = gcs_path.partition("gs://")
    bucket_name, _, blob_path = rest.partition("/")
    bucket = _client().bucket(bucket_name)
    blob = bucket.blob(blob_path)
    return blob.generate_signed_url(expiration=expires_in_seconds)

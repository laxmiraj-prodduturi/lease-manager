import mimetypes
import uuid
from functools import lru_cache

from google.cloud import storage

from app.config import settings


@lru_cache
def _client() -> storage.Client:
    return storage.Client.from_service_account_json(settings.google_service_account_file)


def upload_signed_lease(owner_id: str, property_id: str, tenant_id: str, filename: str, content: bytes) -> str:
    """Uploads a signed lease PDF under an owner/property/tenant folder and
    returns its GCS path. Owner-prefixed since property_id/tenant_id are
    address/name-derived slugs that aren't unique across owners.
    """
    bucket = _client().bucket(settings.gcs_bucket_name)
    blob_path = f"{owner_id}/{property_id}/{tenant_id}/{filename}"
    blob = bucket.blob(blob_path)
    blob.upload_from_string(content, content_type="application/pdf")
    return f"gs://{settings.gcs_bucket_name}/{blob_path}"


def upload_document(owner_id: str, document_type: str, filename: str, content: bytes) -> str:
    """Uploads an arbitrary classified document (insurance, signed_lease,
    other) under an owner/type-scoped folder and returns its GCS path.
    """
    bucket = _client().bucket(settings.gcs_bucket_name)
    blob_path = f"{owner_id}/documents/{document_type}/{uuid.uuid4().hex[:8]}-{filename}"
    blob = bucket.blob(blob_path)
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    blob.upload_from_string(content, content_type=content_type)
    return f"gs://{settings.gcs_bucket_name}/{blob_path}"


def delete_object(gcs_path: str) -> None:
    """Deletes a gs://bucket/path object, e.g. when an uploaded document's
    classification is cancelled rather than confirmed.
    """
    _, _, rest = gcs_path.partition("gs://")
    bucket_name, _, blob_path = rest.partition("/")
    bucket = _client().bucket(bucket_name)
    bucket.blob(blob_path).delete()


def signed_download_url(gcs_path: str, expires_in_seconds: int = 3600) -> str:
    """Turns a gs://bucket/path reference into a time-limited signed HTTPS URL."""
    _, _, rest = gcs_path.partition("gs://")
    bucket_name, _, blob_path = rest.partition("/")
    bucket = _client().bucket(bucket_name)
    blob = bucket.blob(blob_path)
    return blob.generate_signed_url(expiration=expires_in_seconds)

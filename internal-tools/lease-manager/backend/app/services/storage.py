"""S3 object storage for signed leases and uploaded documents.

Replaces the earlier Google Cloud Storage service. Works against AWS S3 or
any S3-compatible endpoint (Cloudflare R2, MinIO, Backblaze B2) by setting
S3_ENDPOINT_URL; leave it empty for AWS.

Credentials come from S3_ACCESS_KEY_ID/S3_SECRET_ACCESS_KEY when set, and
otherwise from boto3's normal chain (instance/task IAM role, ~/.aws,
AWS_* environment variables), so a deployed instance needn't hold
long-lived keys.

Every object key is prefixed with the owning owner_id, and every operation
that addresses an existing object takes owner_id and refuses a key outside
that owner's prefix. The stored reference is an `s3://bucket/key` URI, but
it is never trusted as an authorisation token - it comes back from the
client on the document-apply flow, so it is re-checked against the caller
every time.
"""
import asyncio
import mimetypes
import posixpath
import uuid
from functools import lru_cache

import boto3
from botocore.config import Config

from app.config import settings


class NotOwnedError(Exception):
    """Raised when a storage URI doesn't belong to the calling owner (or
    isn't in this app's bucket at all). Routers turn this into a 404 -
    the same answer a nonexistent object gets, so it can't be used to
    probe what other owners have stored.
    """


@lru_cache
def _client():
    return boto3.client(
        "s3",
        region_name=settings.s3_region or None,
        endpoint_url=settings.s3_endpoint_url or None,
        aws_access_key_id=settings.s3_access_key_id or None,
        aws_secret_access_key=settings.s3_secret_access_key or None,
        # SigV4 is required by newer AWS regions and by R2; path-style
        # addressing keeps MinIO and bucket names with dots working.
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _safe_name(filename: str) -> str:
    """Last path segment only, so an upload named '../../x.pdf' can't
    shape the key beyond its owner's prefix.
    """
    return posixpath.basename((filename or "file").replace("\\", "/")) or "file"


def uri_for(key: str) -> str:
    return f"s3://{settings.s3_bucket_name}/{key}"


def parse_uri(uri: str) -> tuple[str, str]:
    """'s3://bucket/a/b.pdf' -> ('bucket', 'a/b.pdf')."""
    _, _, rest = (uri or "").partition("s3://")
    bucket, _, key = rest.partition("/")
    return bucket, key


def key_for_owner(owner_id: str, uri: str) -> str:
    """The object key this URI points at, if and only if it is in this
    app's bucket and under the given owner's prefix. Raises NotOwnedError
    otherwise.
    """
    bucket, key = parse_uri(uri)
    if bucket != settings.s3_bucket_name or not key:
        raise NotOwnedError("Storage reference is not in this app's bucket")
    if not key.startswith(f"{owner_id}/"):
        raise NotOwnedError("Storage reference does not belong to this owner")
    return key


async def _put(key: str, content: bytes, content_type: str) -> str:
    # boto3 is blocking; off-thread so one upload doesn't stall the loop
    # for every other owner's request.
    await asyncio.to_thread(
        _client().put_object,
        Bucket=settings.s3_bucket_name,
        Key=key,
        Body=content,
        ContentType=content_type,
    )
    return uri_for(key)


async def upload_signed_lease(
    owner_id: str, property_id: str, tenant_id: str, filename: str, content: bytes
) -> str:
    """Stores a signed lease PDF under owner/property/tenant and returns its
    s3:// URI. Owner-prefixed because property_id/tenant_id are
    address/name-derived slugs that aren't unique across owners.
    """
    key = f"{owner_id}/{property_id}/{tenant_id}/{_safe_name(filename)}"
    return await _put(key, content, "application/pdf")


async def upload_document(owner_id: str, document_type: str, filename: str, content: bytes) -> str:
    """Stores an arbitrary classified document (insurance, signed_lease,
    other) under an owner/type-scoped prefix and returns its s3:// URI.
    """
    name = _safe_name(filename)
    key = f"{owner_id}/documents/{_safe_name(document_type)}/{uuid.uuid4().hex[:8]}-{name}"
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return await _put(key, content, content_type)


async def delete_object(owner_id: str, uri: str) -> None:
    """Deletes one of this owner's objects, e.g. when an uploaded
    document's classification is cancelled rather than confirmed.
    """
    key = key_for_owner(owner_id, uri)
    await asyncio.to_thread(
        _client().delete_object, Bucket=settings.s3_bucket_name, Key=key
    )


async def download_url(owner_id: str, uri: str, expires_in_seconds: int = 3600) -> str:
    """A time-limited presigned HTTPS URL for one of this owner's objects."""
    key = key_for_owner(owner_id, uri)
    return await asyncio.to_thread(
        _client().generate_presigned_url,
        "get_object",
        Params={"Bucket": settings.s3_bucket_name, "Key": key},
        ExpiresIn=expires_in_seconds,
    )


# ---------------------------------------------------------------------------
# Shared objects
# ---------------------------------------------------------------------------
#
# Documents that are the same for every owner (e.g. state-published
# disclosure booklets attached to every lease) live once under a "shared/"
# prefix instead of being copied into each owner's space. They're only ever
# read by the server and are never handed to a client by URI.

SHARED_PREFIX = "shared/"


def is_configured() -> bool:
    return bool(settings.s3_bucket_name)


async def put_shared(key: str, content: bytes, content_type: str) -> str:
    if not key.startswith(SHARED_PREFIX):
        raise ValueError(f"Shared keys live under {SHARED_PREFIX}")
    return await _put(key, content, content_type)


async def get_shared(key: str) -> bytes:
    if not key.startswith(SHARED_PREFIX):
        raise ValueError(f"Shared keys live under {SHARED_PREFIX}")
    response = await asyncio.to_thread(_client().get_object, Bucket=settings.s3_bucket_name, Key=key)
    return await asyncio.to_thread(response["Body"].read)

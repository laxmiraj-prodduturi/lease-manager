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


async def download_url(
    owner_id: str,
    uri: str,
    expires_in_seconds: int = 3600,
    file_name: str | None = None,
    content_type: str | None = None,
    inline: bool = True,
) -> str:
    """A time-limited presigned HTTPS URL for one of this owner's objects.
    `file_name` is what the browser saves it as; `inline` opens it in the
    browser rather than downloading.
    """
    key = key_for_owner(owner_id, uri)
    params = {"Bucket": settings.s3_bucket_name, "Key": key}
    if file_name:
        disposition = "inline" if inline else "attachment"
        params["ResponseContentDisposition"] = f'{disposition}; filename="{_safe_name(file_name)}"'
    if content_type:
        params["ResponseContentType"] = content_type
    return await asyncio.to_thread(
        _client().generate_presigned_url, "get_object", Params=params, ExpiresIn=expires_in_seconds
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


# ---------------------------------------------------------------------------
# Filed documents and staged uploads
# ---------------------------------------------------------------------------
#
# A filed document's key is
#   {owner_id}/{property_id}/{document_type}/{property_id}_{document_type}_{timestamp}.{ext}
# The file name itself is property, type and upload time (UTC, to the
# second), so names sort by date and say what they are; the owner_id prefix
# is what isolates owners, since property_ids are only unique per owner.
#
# Uploads land in staging first ("staging/{owner_id}/..."), because the
# property and type aren't known until the document has been read and the
# owner has confirmed. Staging sits at the top of the bucket so one S3
# lifecycle rule can expire anything never filed.

STAGING_PREFIX = "staging/"


def timestamp_for_key(when) -> str:
    """20261004T153012Z - UTC, second precision, sortable."""
    return when.strftime("%Y%m%dT%H%M%SZ")


def document_key(owner_id: str, property_id: str, document_type: str, when, ext: str, suffix: str = "") -> str:
    prop, kind = _safe_name(property_id), _safe_name(document_type)
    name = f"{prop}_{kind}_{timestamp_for_key(when)}{suffix}.{ext}"
    return f"{owner_id}/{prop}/{kind}/{name}"


def staging_key(owner_id: str, document_id: str, ext: str) -> str:
    return f"{STAGING_PREFIX}{owner_id}/{_safe_name(document_id)}.{ext}"


async def put_object(key: str, content: bytes, content_type: str, metadata: dict | None = None) -> str:
    """Server-side write of an object whose key the server built itself."""
    await asyncio.to_thread(
        _client().put_object,
        Bucket=settings.s3_bucket_name,
        Key=key,
        Body=content,
        ContentType=content_type,
        Metadata=metadata or {},
    )
    return uri_for(key)


async def get_object(key: str) -> bytes:
    response = await asyncio.to_thread(_client().get_object, Bucket=settings.s3_bucket_name, Key=key)
    return await asyncio.to_thread(response["Body"].read)


async def move_object(src_key: str, dest_key: str) -> str:
    """Copies within the bucket (metadata and type carried over), then
    removes the source. Returns the destination's s3:// URI.
    """
    bucket = settings.s3_bucket_name
    await asyncio.to_thread(
        _client().copy_object, Bucket=bucket, Key=dest_key, CopySource={"Bucket": bucket, "Key": src_key}
    )
    await asyncio.to_thread(_client().delete_object, Bucket=bucket, Key=src_key)
    return uri_for(dest_key)

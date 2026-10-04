"""Documents appended to the end of every lease package, so the owner sends
and the tenants sign one document rather than a lease plus loose handouts.

Today that's the CDPH booklet "Information on Dampness and Mold for Renters
in California", which landlords must give prospective tenants before the
lease is signed (Health & Safety Code § 26148) and which paragraph 39A of
the lease has the tenant acknowledge receiving.

The booklet's home is S3 (one shared copy for every owner - upload it with
scripts/upload_lease_attachments.py). A copy is also bundled with the lease
templates and used whenever S3 isn't configured or can't be read, so a
lease never goes out without it.
"""
import logging
from pathlib import Path

from app.services import storage

log = logging.getLogger(__name__)

ATTACHMENTS_DIR = Path(__file__).resolve().parent.parent.parent / "lease_pipeline" / "attachments"

MOLD_BOOKLET_FILE = "cdph-mold-booklet-2021-05.pdf"
MOLD_BOOKLET_KEY = f"{storage.SHARED_PREFIX}lease-attachments/{MOLD_BOOKLET_FILE}"

# Appended in this order, after the lease and its addenda.
LEASE_ATTACHMENTS = [(MOLD_BOOKLET_KEY, MOLD_BOOKLET_FILE)]

# The booklets don't change, so each is fetched from S3 once per process.
_cache: dict[str, bytes] = {}


def bundled(file_name: str) -> bytes:
    return (ATTACHMENTS_DIR / file_name).read_bytes()


async def _load(key: str, file_name: str) -> bytes:
    if key in _cache:
        return _cache[key]
    content = None
    if storage.is_configured():
        try:
            content = await storage.get_shared(key)
        except Exception as e:  # noqa: BLE001 - any S3 failure falls back to the bundled copy
            log.warning("Couldn't read %s from S3 (%s); using the bundled copy", key, e)
    if content is None:
        content = bundled(file_name)
    _cache[key] = content
    return content


async def lease_attachments() -> list[bytes]:
    """Every document appended to a lease package, as PDF bytes, in order."""
    return [await _load(key, file_name) for key, file_name in LEASE_ATTACHMENTS]

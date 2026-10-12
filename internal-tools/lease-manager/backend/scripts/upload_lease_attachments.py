"""Uploads the documents appended to every lease (the CDPH mold booklet) to
S3, where app/services/attachments.py reads them from. Re-run it after
replacing a file in lease_pipeline/attachments/ with a newer edition.

Run manually, not imported by the app at runtime:

    cd backend && source .venv/bin/activate
    python -m scripts.upload_lease_attachments
"""
import asyncio
import sys

from app.services import attachments, storage


async def upload() -> None:
    if not storage.is_configured():
        print("S3_BUCKET_NAME is not set in .env - nothing to upload to.")
        sys.exit(1)
    for key, file_name in attachments.LEASE_ATTACHMENTS:
        uri = await storage.put_shared(key, attachments.bundled(file_name), "application/pdf")
        print(f"Uploaded {file_name} -> {uri}")


if __name__ == "__main__":
    asyncio.run(upload())

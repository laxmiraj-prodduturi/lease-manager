"""Uploads a database backup read from stdin to the bucket's backups/.

Run by deploy/backup.sh, which pipes mongodump into it:

    mongodump --archive --gzip | python -m scripts.upload_backup

Backups expire after 30 days (the bucket's lifecycle rule).
"""
import sys
from datetime import datetime, timezone

from app.config import settings
from app.services.storage import _client

BACKUP_PREFIX = "backups/mongo/"


def main() -> None:
    key = f"{BACKUP_PREFIX}{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.archive.gz"
    _client().upload_fileobj(sys.stdin.buffer, settings.s3_bucket_name, key, ExtraArgs={"ServerSideEncryption": "AES256"})
    print(f"backed up to s3://{settings.s3_bucket_name}/{key}")


if __name__ == "__main__":
    main()

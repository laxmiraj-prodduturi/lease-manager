#!/usr/bin/env bash
# Nightly database backup to S3 (run from cron on the server, see server-setup.sh).
# mongodump runs in the mongo container; the app container uploads it with
# the app's own S3 credentials.
set -euo pipefail
cd "$(dirname "$0")"
set -a; . ./.env; set +a
docker compose exec -T mongo mongodump --quiet --archive --gzip \
  --username "$MONGO_USER" --password "$MONGO_PASSWORD" --authenticationDatabase admin --db "$MONGO_DB_NAME" \
  | docker compose exec -T app python -m scripts.upload_backup

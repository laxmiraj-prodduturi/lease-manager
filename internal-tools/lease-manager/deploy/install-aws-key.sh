#!/usr/bin/env bash
# Creates an access key for the lease-manager-prod IAM user and writes it
# straight into the server's deploy/.env, then restarts the app. The key is
# never printed or saved on this machine. Run from your laptop:
#
#   ./deploy/install-aws-key.sh
#
# To rotate: run it again, then delete the old key in IAM.
set -euo pipefail
HOST=ubuntu@100.59.178.174
SSH=(ssh -i ~/.ssh/laxmi-personal "$HOST")

aws iam create-access-key --user-name lease-manager-prod \
  --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text \
| "${SSH[@]}" 'read -r id secret && cd ~/lease-manager/deploy \
    && sed -i "s|^AWS_ACCESS_KEY_ID=.*|AWS_ACCESS_KEY_ID=$id|; s|^AWS_SECRET_ACCESS_KEY=.*|AWS_SECRET_ACCESS_KEY=$secret|" .env \
    && docker compose up -d app && echo "key installed: ${id:0:8}…"'

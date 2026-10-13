#!/usr/bin/env bash
# Deploys main to the production server, from your laptop:
#
#   ./deploy/deploy.sh               # checks, tests, deploys, waits for health
#   ./deploy/deploy.sh --check       # checks and tests only; doesn't deploy
#   ./deploy/deploy.sh --skip-tests  # deploys without running the tests first
#
# Ships only what's committed on an up-to-date main (git archive), so
# uncommitted edits and unmerged branches never reach production. Server
# settings live in ~/lease-manager/deploy/.env on the server, not here.
set -euo pipefail

HOST=ubuntu@100.59.178.174
KEY=~/.ssh/laxmi-personal
SITE=https://propzeniq.com
SSH=(ssh -i "$KEY" -o ConnectTimeout=10 "$HOST")

skip_tests=false
check_only=false
case "${1:-}" in
  "") ;;
  --skip-tests) skip_tests=true ;;
  --check) check_only=true ;;
  *) echo "Usage: $0 [--check | --skip-tests]" >&2; exit 2 ;;
esac

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31mStopped: %s\033[0m\n' "$*" >&2; exit 1; }

repo=$(git rev-parse --show-toplevel)
app="$repo/internal-tools/lease-manager"
cd "$repo"

say "Checking that main is clean and up to date"
[[ "$(git branch --show-current)" == "main" ]] || fail "you're on '$(git branch --show-current)'. Run: git switch main"
[[ -z "$(git status --porcelain -- internal-tools/lease-manager)" ]] || fail "there are uncommitted changes in internal-tools/lease-manager"
git fetch -q origin main
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || fail "local main differs from GitHub. Run: git pull"
commit=$(git rev-parse --short HEAD)
echo "Deploying $commit: $(git log -1 --format=%s)"

if [[ "$skip_tests" == false ]]; then
  say "Running backend tests"
  if ! out=$(cd "$app/backend" && .venv/bin/python -m pytest -q 2>&1); then
    echo "$out" | tail -25
    fail "backend tests failed"
  fi
  echo "$out" | grep -E "[0-9]+ passed" | tail -1
  say "Building the frontend"
  (cd "$app/frontend" && npm run build >/dev/null 2>&1) || fail "frontend build failed (run 'npm run build' in frontend to see why)"
fi

if [[ "$check_only" == true ]]; then
  printf '\n\033[32mChecks passed for %s. Not deploying (--check).\033[0m\n' "$commit"
  exit 0
fi

say "Copying code to the server"
old_caddy=$("${SSH[@]}" 'sha256sum ~/lease-manager/deploy/Caddyfile 2>/dev/null | cut -d" " -f1' || true)
git archive --format=tar HEAD:internal-tools/lease-manager | "${SSH[@]}" 'tar -x -C ~/lease-manager'
"${SSH[@]}" "echo $commit > ~/lease-manager/DEPLOYED_COMMIT"
new_caddy=$("${SSH[@]}" 'sha256sum ~/lease-manager/deploy/Caddyfile | cut -d" " -f1')

say "Rebuilding and restarting the app"
"${SSH[@]}" 'cd ~/lease-manager/deploy && docker compose up -d --build 2>&1 | tail -3 && docker image prune -f >/dev/null'
if [[ "$old_caddy" != "$new_caddy" ]]; then
  # The Caddyfile is mounted as a single file; a replaced file isn't seen
  # until the container restarts.
  say "Caddyfile changed, restarting Caddy"
  "${SSH[@]}" 'cd ~/lease-manager/deploy && docker compose restart caddy 2>&1 | tail -1'
fi

say "Waiting for $SITE to come back"
for _ in $(seq 1 40); do
  if curl -sf --max-time 5 "$SITE/api/health" >/dev/null; then
    printf '\n\033[32mDone: %s is live at %s\033[0m\n' "$commit" "$SITE"
    exit 0
  fi
  sleep 3
done
fail "the site didn't answer within 2 minutes. On the server: cd ~/lease-manager/deploy && docker compose logs --tail 50 app"

#!/usr/bin/env bash
#
# Starts the lease-manager backend and frontend together, and stops both
# when you press Ctrl+C.
#
#   ./dev.sh
#
# Ports are pinned and bound to 127.0.0.1 on purpose. Other local projects
# (a Docker stack, another app) have grabbed 8000/5173 here before, and
# because Docker publishes on the IPv6 wildcard while these bind IPv4,
# requests to "localhost" quietly went to the wrong app instead of failing.
# So: unusual ports, explicit 127.0.0.1, and a hard abort if either port is
# already taken.
set -euo pipefail

BACKEND_PORT=8010
FRONTEND_PORT=5180
HOST=127.0.0.1

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
VENV_PY="$BACKEND/.venv/bin/python"

die() { echo "error: $*" >&2; exit 1; }

port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

# --- preflight: fail early with a usable message ---------------------------
[ -x "$VENV_PY" ] || die "no virtualenv at $BACKEND/.venv - see README 'Backend setup'"
[ -f "$BACKEND/.env" ] || die "missing $BACKEND/.env - copy .env.example and fill it in"
[ -d "$FRONTEND/node_modules" ] || die "frontend deps not installed - run 'npm install' in $FRONTEND"

for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  if port_busy "$port"; then
    echo "error: port $port is already in use. What's holding it:" >&2
    lsof -nP -iTCP:"$port" -sTCP:LISTEN >&2
    die "stop that process (or the Docker container publishing it) and retry"
  fi
done

if ! nc -z "$HOST" 27017 >/dev/null 2>&1; then
  die "MongoDB isn't listening on 27017 - start it with 'brew services start mongodb-community'"
fi

# --- shut both down together ----------------------------------------------
pids=()
cleanup() {
  trap - INT TERM EXIT
  echo ""
  echo "stopping…"
  for pid in "${pids[@]:-}"; do
    [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

# --- start ----------------------------------------------------------------
echo "backend   http://$HOST:$BACKEND_PORT"
cd "$BACKEND"
"$VENV_PY" -m uvicorn app.main:app --reload --host "$HOST" --port "$BACKEND_PORT" &
pids+=($!)

echo "frontend  http://$HOST:$FRONTEND_PORT"
cd "$FRONTEND"
npm run dev -- --host "$HOST" --port "$FRONTEND_PORT" --strictPort &
pids+=($!)

echo ""
echo "open http://$HOST:$FRONTEND_PORT  (Ctrl+C stops both)"
echo ""

# If either one dies on its own, take the other down too rather than
# leaving a half-running app that 404s in confusing ways. (Polled rather
# than `wait -n`, which macOS's stock bash 3.2 doesn't support.)
while kill -0 "${pids[0]}" 2>/dev/null && kill -0 "${pids[1]}" 2>/dev/null; do
  sleep 1
done

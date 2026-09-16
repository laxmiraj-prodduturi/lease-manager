#!/usr/bin/env bash
#
# First-time setup for a fresh clone: MongoDB, the Python venv, the backend
# .env (with a generated JWT secret), and the frontend's npm deps.
#
#   ./setup.sh
#
# Safe to re-run - every step checks for what it needs first and skips work
# that's already done. It never overwrites an existing .env.
#
# Afterwards: ./dev.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
MONGO_PORT=27017

ok()   { printf "  ✓ %s\n" "$*"; }
info() { printf "  → %s\n" "$*"; }
warn() { printf "  ! %s\n" "$*"; }
die()  { printf "error: %s\n" "$*" >&2; exit 1; }

echo "Lease Manager setup"
echo

# --- MongoDB ---------------------------------------------------------------
echo "MongoDB"
if nc -z 127.0.0.1 "$MONGO_PORT" >/dev/null 2>&1; then
  ok "already listening on $MONGO_PORT"
else
  case "$(uname -s)" in
    Darwin)
      command -v brew >/dev/null 2>&1 || die "Homebrew not found - install it, or start MongoDB yourself on $MONGO_PORT"
      if ! brew list mongodb-community >/dev/null 2>&1; then
        info "installing mongodb-community (this takes a few minutes)"
        brew tap mongodb/brew >/dev/null
        brew install mongodb-community
      fi
      info "starting mongodb-community as a background service"
      brew services start mongodb-community >/dev/null
      ;;
    Linux)
      die "start MongoDB on $MONGO_PORT first (e.g. 'sudo systemctl start mongod', or a container:
       docker run -d --name lease-mongo -p 27017:27017 -v lease-mongo:/data/db mongo:7)"
      ;;
    *) die "unsupported platform - start MongoDB on $MONGO_PORT yourself" ;;
  esac

  for _ in $(seq 1 30); do
    nc -z 127.0.0.1 "$MONGO_PORT" >/dev/null 2>&1 && break
    sleep 1
  done
  nc -z 127.0.0.1 "$MONGO_PORT" >/dev/null 2>&1 || die "MongoDB didn't come up on $MONGO_PORT"
  ok "listening on $MONGO_PORT"
fi
# No database or collection creation needed: Mongo makes them on first
# write, and the app builds every index at startup (db.init_indexes()).
ok "no schema step needed - indexes are created on first app start"
echo

# --- Backend ---------------------------------------------------------------
echo "Backend"
cd "$BACKEND"
if [ -x ".venv/bin/python" ]; then
  ok "virtualenv exists"
else
  PY="$(command -v python3.13 || command -v python3.12 || command -v python3.11 || command -v python3)"
  [ -n "$PY" ] || die "no python3 found - install Python 3.11 or newer"
  # The agent dependencies use typing features added in 3.11, and a venv
  # built on 3.10 fails later at pip install with a confusing error.
  "$PY" - <<'PYCHECK' || die "found $("$PY" --version) at $PY, but Python 3.11+ is required (macOS: brew install python@3.12)"
import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)
PYCHECK
  "$PY" -m venv .venv || die "couldn't create a virtualenv with $PY"
  ok "created virtualenv ($("$PY" --version))"
fi

info "installing Python dependencies"
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt
ok "dependencies installed"

if [ -f .env ]; then
  ok ".env already exists (left untouched)"
else
  cp .env.example .env
  # A real random secret by default; an empty one would silently sign every
  # session cookie with "", making them forgeable.
  SECRET="$(openssl rand -hex 32)"
  if sed --version >/dev/null 2>&1; then
    sed -i "s|^JWT_SECRET=.*|JWT_SECRET=$SECRET|" .env          # GNU
  else
    sed -i '' "s|^JWT_SECRET=.*|JWT_SECRET=$SECRET|" .env       # BSD/macOS
  fi
  ok "created .env with a generated JWT_SECRET"
  warn "still to fill in by hand: OPENAI_API_KEY (chat), S3_BUCKET_NAME + credentials"
  warn "(document uploads), GOOGLE_PLACES_API_KEY (address autocomplete)"
fi
echo

# --- Frontend --------------------------------------------------------------
echo "Frontend"
cd "$FRONTEND"
command -v npm >/dev/null 2>&1 || die "npm not found - install Node.js 18+"
if [ -d node_modules ]; then
  ok "node_modules present"
else
  info "installing npm dependencies"
  npm install --silent
  ok "dependencies installed"
fi
[ -f .env ] || { cp .env.example .env; ok "created frontend/.env"; }
echo

echo "Done. Start both halves with:  ./dev.sh"
echo "Then open http://127.0.0.1:5180 and use Sign up to create the first owner account."

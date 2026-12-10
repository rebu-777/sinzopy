#!/usr/bin/env bash
# Deploy the main branch on the VPS. Run on the server from the repo checkout.
# Usage: scripts/deploy.sh
set -euo pipefail

APP_DIR=${APP_DIR:-/opt/sinzopy-app}
BRANCH=${BRANCH:-main}
BACKEND_PORT=${BACKEND_PORT:-8002}
HEALTH_URL=${HEALTH_URL:-http://127.0.0.1:$BACKEND_PORT/api/health}
COMPOSE="docker compose -p sinzopy -f deploy/docker-compose.yml"

cd "$APP_DIR"

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "working tree dirty in $APP_DIR; commit or stash first" >&2
  exit 1
fi

PREV=$(git rev-parse HEAD)
echo "==> pull $BRANCH"
git fetch origin "$BRANCH"
git checkout -q "$BRANCH"
git pull -q --ff-only origin "$BRANCH"

deploy() {
  echo "==> frontend build"
  (cd frontend && yarn install --frozen-lockfile && yarn build)
  echo "==> backend restart"
  $COMPOSE up -d --build backend
  echo "==> health check $HEALTH_URL"
  for _ in $(seq 1 30); do
    if curl -fsS -m 3 "$HEALTH_URL" >/dev/null; then
      echo "healthy"
      return 0
    fi
    sleep 2
  done
  echo "health check failed" >&2
  return 1
}

if deploy; then
  echo "deployed $BRANCH at $(git rev-parse --short HEAD)"
else
  echo "==> rollback to $PREV" >&2
  git checkout -q "$PREV"
  if deploy; then
    echo "rolled back; previous version healthy" >&2
  else
    echo "ROLLBACK DEPLOY ALSO FAILED - manual intervention needed" >&2
  fi
  exit 1
fi

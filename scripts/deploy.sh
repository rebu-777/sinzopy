#!/usr/bin/env bash
# Deploy on the VPS: pull the branch, build the frontend, rebuild the live backend.
# Run on the server:  cd /opt/sinzopy-app && bash scripts/deploy.sh
#
# TWO app stacks share this host. Never cross them:
#   /opt/paygate     -> sinzopy.com,     backend 127.0.0.1:8001
#   /opt/sinzopy-app -> app.sinzopy.com, backend 127.0.0.1:8002   <- this script
#
# The live app.sinzopy.com stack is defined by the compose file that lives on the
# SERVER (deploy/docker-compose.sinzopy.yml, untracked). The repo's own
# deploy/docker-compose.yml is a THIRD stack: project "sinzopy", a brand-new EMPTY
# mongo volume, and it publishes 8001 by default. Starting it collides with the
# sinzopy.com stack and, with the health check below pointing at 8002, the deploy
# then reports success against the stack it never touched.
set -euo pipefail

APP_DIR=${APP_DIR:-/opt/sinzopy-app}
BRANCH=${BRANCH:-main}
BACKEND_PORT=${BACKEND_PORT:-8002}
SERVICE=${SERVICE:-backend}
HEALTH_URL=${HEALTH_URL:-http://127.0.0.1:$BACKEND_PORT/api/health}

cd "$APP_DIR"

# The live stack's compose file, unless COMPOSE_FILE says otherwise.
if [ -z "${COMPOSE_FILE:-}" ]; then
  for f in deploy/docker-compose.sinzopy.yml deploy/docker-compose.app.yml; do
    if [ -f "$f" ]; then COMPOSE_FILE=$f; break; fi
  done
fi
if [ -z "${COMPOSE_FILE:-}" ]; then
  {
    echo "No live compose file found (looked for deploy/docker-compose.sinzopy.yml)."
    echo "The running stack's file is:"
    echo "  docker inspect \$(docker ps -qf name=backend) \\"
    echo "    --format '{{index .Config.Labels \"com.docker.compose.project.config_files\"}}'"
    echo "Then re-run with COMPOSE_FILE=<path>. Do NOT fall back to deploy/docker-compose.yml:"
    echo "it is a different stack with an empty database, publishing the port the"
    echo "sinzopy.com app already owns."
  } >&2
  exit 1
fi
COMPOSE="docker compose ${COMPOSE_PROJECT:+-p $COMPOSE_PROJECT} -f $COMPOSE_FILE"

# compose reads the published port from BACKEND_PORT, so it must be exported. But a
# file with a fixed port must be left alone, or this would try to republish it.
if grep -q 'BACKEND_PORT' "$COMPOSE_FILE" 2>/dev/null; then
  export BACKEND_PORT
fi

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "working tree dirty in $APP_DIR; commit or stash first" >&2
  exit 1
fi

PREV=$(git rev-parse HEAD)
echo "==> pull $BRANCH"
git fetch -q origin "$BRANCH"
git checkout -q "$BRANCH"
git pull -q --ff-only origin "$BRANCH"

deploy() {
  echo "==> frontend build"
  (cd frontend && yarn install --frozen-lockfile && yarn build)

  echo "==> backend rebuild ($COMPOSE_FILE, service $SERVICE, published port $BACKEND_PORT)"
  $COMPOSE up -d --build "$SERVICE"

  # `compose up` returns 0 even when the container never started (a port clash does
  # exactly that), and the health check below would then pass against whatever else
  # already owns that port. Check the container itself.
  cid=$($COMPOSE ps -q "$SERVICE" || true)
  if [ -z "$cid" ]; then
    echo "no container for service $SERVICE" >&2
    $COMPOSE logs --tail 40 "$SERVICE" >&2 || true
    return 1
  fi
  if [ "$(docker inspect -f '{{.State.Running}}' "$cid" 2>/dev/null)" != "true" ]; then
    echo "container $cid is not running ($(docker inspect -f '{{.State.Status}}' "$cid" 2>/dev/null)):" >&2
    docker logs --tail 40 "$cid" >&2 || true
    return 1
  fi
  echo "==> container $cid published: $(docker port "$cid" | tr '\n' ' ')"
  if ! docker port "$cid" | grep -q ":$BACKEND_PORT$"; then
    echo "container $cid does not publish $BACKEND_PORT:" >&2
    docker port "$cid" >&2 || true
    return 1
  fi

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

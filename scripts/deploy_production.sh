#!/bin/sh
set -eu

cd "${SERVER_PROJECT_DIR:-$HOME/business-automation}"
git fetch origin main
if [ "$(git rev-parse FETCH_HEAD)" != "$DEPLOY_SHA" ]; then
  echo "Skipping deployment because main has moved past $DEPLOY_SHA"
  exit 0
fi

git merge --ff-only "$DEPLOY_SHA"
test "$(git rev-parse HEAD)" = "$DEPLOY_SHA"
test -f .env
grep -q '^APP_ENV=production$' .env

docker_config=$(mktemp -d)
trap 'rm -f -- "$docker_config/config.json"; rmdir -- "$docker_config"' EXIT
registry_auth=$(printf '%s:%s' "$GHCR_USER" "$GHCR_TOKEN" | base64 | tr -d '\n')
printf '{"auths":{"ghcr.io":{"auth":"%s"}}}\n' "$registry_auth" > "$docker_config/config.json"
unset GHCR_TOKEN registry_auth

docker --config "$docker_config" pull "$BACKEND_IMAGE"
docker --config "$docker_config" pull "$FRONTEND_IMAGE"

export COMPOSE_PROJECT_NAME=knowledge-production
export COMPOSE_FILE=docker-compose.yml:docker-compose.production.yml
docker compose up --no-build --no-deps --wait --wait-timeout 180 backend frontend

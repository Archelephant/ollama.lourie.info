#!/usr/bin/env bash
#
# Pull the latest image, recreate the container only when the image changed,
# verify it responds, roll back on failure, and clean up old dangling images.
#
# Intended for cron/systemd timer on the Docker host.
# Config via environment variables; defaults match DEPLOY.md.

set -Eeuo pipefail

PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# Optional deploy-only settings (GHCR_USER/GHCR_TOKEN/IMAGE/...).
DEPLOY_ENV_FILE="${DEPLOY_ENV_FILE:-/etc/ollama-status-deploy.env}"
if [[ -r "$DEPLOY_ENV_FILE" ]]; then
    set -a
    # shellcheck disable=SC1090
    . "$DEPLOY_ENV_FILE"
    set +a
fi

IMAGE="${IMAGE:-ghcr.io/archelephant/ollama.lourie.info:latest}"
CONTAINER="${CONTAINER:-ollama-status}"
ENV_FILE="${ENV_FILE:-/opt/ollama-status/.env}"
PORT_BINDING="${PORT_BINDING:-127.0.0.1:5000:5000}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:5000/}"
PREVIOUS_TAG="${PREVIOUS_TAG:-ollama-status:previous}"
LOCK_FILE="${LOCK_FILE:-/tmp/ollama-status-deploy.lock}"
DOCKER_RUN_ARGS="${DOCKER_RUN_ARGS:-}"

log() {
    printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$*"
}

fail() {
    log "ERROR: $*"
    exit 1
}

command -v docker >/dev/null 2>&1 || fail "docker not found"
command -v curl >/dev/null 2>&1 || fail "curl not found"
[[ -r "$ENV_FILE" ]] || fail "env file not readable: $ENV_FILE"

# Prevent overlapping cron/manual runs.
if command -v flock >/dev/null 2>&1; then
    exec 9>"$LOCK_FILE"
    flock -n 9 || {
        log "another deploy is already running, skipping"
        exit 0
    }
fi

# Optional login for a private GHCR package.
if [[ -n "${GHCR_TOKEN:-}" ]]; then
    [[ -n "${GHCR_USER:-}" ]] || fail "GHCR_USER is required when GHCR_TOKEN is set"
    printf '%s' "$GHCR_TOKEN" |
        docker login ghcr.io -u "$GHCR_USER" --password-stdin >/dev/null
fi

old_image_id=""
if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
    old_image_id="$(docker inspect -f '{{.Image}}' "$CONTAINER")"
fi

log "Pulling $IMAGE"
docker pull "$IMAGE" >/dev/null
new_image_id="$(docker image inspect -f '{{.Id}}' "$IMAGE")"

running="false"
if docker container inspect "$CONTAINER" >/dev/null 2>&1; then
    running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER")"
fi

if [[ "$old_image_id" == "$new_image_id" && "$running" == "true" ]]; then
    log "Already up to date: $IMAGE"
    exit 0
fi

# Keep exactly one previous image for rollback.
if [[ -n "$old_image_id" ]]; then
    docker tag "$old_image_id" "$PREVIOUS_TAG"
fi

run_container() {
    local image="$1"
    # shellcheck disable=SC2086
    docker run -d \
        --name "$CONTAINER" \
        --restart unless-stopped \
        --env-file "$ENV_FILE" \
        -p "$PORT_BINDING" \
        $DOCKER_RUN_ARGS \
        "$image" >/dev/null
}

log "Recreating $CONTAINER with $IMAGE"
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
run_container "$IMAGE"

health_ok=false
for _ in {1..30}; do
    if curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then
        health_ok=true
        break
    fi
    sleep 1
done

if [[ "$health_ok" != "true" ]]; then
    log "Health check failed: $HEALTH_URL"

    if docker image inspect "$PREVIOUS_TAG" >/dev/null 2>&1; then
        log "Rolling back to $PREVIOUS_TAG"
        docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
        run_container "$PREVIOUS_TAG"

        if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
            log "Rollback succeeded"
        else
            log "Rollback health check also failed"
        fi
    fi

    exit 1
fi

image_ref="$(docker image inspect -f '{{index .RepoDigests 0}}' "$IMAGE" 2>/dev/null || echo "$new_image_id")"
log "Deployed: $image_ref"

# Old "latest" images are now dangling; keep the previous tag for rollback.
docker image prune -f >/dev/null
log "Cleanup done"

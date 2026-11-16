#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$script_dir/lib.sh"
export LOG_SCOPE=deploy

readonly WAIT_TIMEOUT_SECONDS="${DEPLOY_WAIT_TIMEOUT_SECONDS:-180}"
readonly SCANNER_WAIT_TIMEOUT_SECONDS="${DEPLOY_SCANNER_WAIT_TIMEOUT_SECONDS:-900}"
readonly READY_ATTEMPTS="${DEPLOY_READY_ATTEMPTS:-12}"
readonly READY_DELAY_SECONDS="${DEPLOY_READY_DELAY_SECONDS:-5}"
readonly CURRENT_TAG_FILE="${STATE_DIR}/current-tag"
readonly PREVIOUS_TAG_FILE="${STATE_DIR}/previous-tag"
readonly CURRENT_RELEASE_FILE="${STATE_DIR}/current-release"
readonly PREVIOUS_RELEASE_FILE="${STATE_DIR}/previous-release"
readonly PREVIOUS_ENV_FILE="${STATE_DIR}/previous.env"
readonly RELEASE_PATTERN='^[0-9A-Za-z][0-9A-Za-z.+-]{0,63}$'
readonly MIGRATION_URL_PATTERN='^postgres(ql)?://[^[:space:]]+$'
readonly LOCK_FILE="${STATE_DIR}/deploy.lock"
readonly LOG_FILE="${LOG_DIR}/deploy.log"

usage() {
  cat <<USAGE
Usage: deploy.sh <image-tag> [release-version] < migration-url

Deploys motionile-api and motionile-worker images tagged <image-tag> and
exposes <release-version> (default sha-<first 12 characters of the tag>) as
RELEASE_VERSION. Reads the owner DATABASE_MIGRATION_URL as one line on stdin (the
deploy workflow fetches it from /motionile-deploy/<env>/, which the instance role
cannot read), writes it to $MIGRATION_ENV_FILE for the migrate runs only and deletes
that file when the deployment ends, whatever the outcome.
It renders $ENV_FILE from SSM, pulls the images, runs migrations as the owner role,
grants the DML-only runtime role its privileges and checks that it owns nothing,
syncs the seeds, waits up to ${SCANNER_WAIT_TIMEOUT_SECONDS}s for the ClamAV scanner to
load its signatures, and only then restarts every service (worker-render scaled to 0
while RENDER_ON_ECS is true, because ECS runs it) with the new environment, waits for
health checks and for /health/ready to confirm Postgres and Redis are reachable.
A failure before the restart restores the previous environment file and leaves the
running services untouched; a failure after it restarts the previous tag with the
previous environment. Either way it exits non-zero.
USAGE
}

default_release() {
  printf 'sha-%s' "${1:0:12}"
}

write_images_env() {
  local tag="$1"
  local release="$2"
  local temporary_file
  temporary_file=$(mktemp "${IMAGES_ENV_FILE}.XXXXXX")
  {
    printf "MOTIONILE_API_IMAGE='%s:%s'\n" "$(env_value IMAGE_REPOSITORY_API)" "$tag"
    printf "MOTIONILE_WORKER_IMAGE='%s:%s'\n" "$(env_value IMAGE_REPOSITORY_WORKER)" "$tag"
    printf "RELEASE_VERSION='%s'\n" "$release"
  } >"$temporary_file"
  mv -f "$temporary_file" "$IMAGES_ENV_FILE"
}

forget_migration_env() {
  rm -f "$MIGRATION_ENV_FILE" "${MIGRATION_ENV_FILE}".??????
}

write_migration_env() {
  local migration_url="$1"
  local temporary_file
  temporary_file=$(umask 077 && mktemp "${MIGRATION_ENV_FILE}.XXXXXX")
  printf "DATABASE_MIGRATION_URL='%s'\n" "$migration_url" >"$temporary_file"
  chmod 600 "$temporary_file"
  mv -f "$temporary_file" "$MIGRATION_ENV_FILE"
}

read_migration_url() {
  local migration_url=""
  [[ ! -t 0 ]] || die "pipe DATABASE_MIGRATION_URL on stdin; the deploy workflow reads it from /motionile-deploy/<env>/"
  IFS= read -r migration_url || true
  [[ -n "$migration_url" ]] || die "no DATABASE_MIGRATION_URL on stdin; the deploy workflow reads it from /motionile-deploy/<env>/"
  [[ "$migration_url" =~ $MIGRATION_URL_PATTERN ]] || die "the DATABASE_MIGRATION_URL on stdin is not a PostgreSQL URL"
  [[ "$migration_url" != *"'"* ]] || die "the DATABASE_MIGRATION_URL on stdin contains a single quote"
  write_migration_env "$migration_url"
}

snapshot_environment() {
  rm -f "$PREVIOUS_ENV_FILE"
  if [[ -f "$ENV_FILE" ]]; then
    cp -p "$ENV_FILE" "$PREVIOUS_ENV_FILE"
  fi
}

restore_environment() {
  if [[ -f "$PREVIOUS_ENV_FILE" ]]; then
    mv -f "$PREVIOUS_ENV_FILE" "$ENV_FILE"
    log "restored the previous environment file"
    return 0
  fi
  return 1
}

environment_committed=no

finish() {
  forget_migration_env
  if [[ "$environment_committed" != "yes" ]]; then
    restore_environment || true
  fi
}

registry_login() {
  local registry
  registry=$(env_value ECR_REGISTRY)
  log "logging in to $registry"
  aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$registry" >/dev/null
}

pull_images() {
  local tag="$1"
  log "pulling images tagged $tag"
  docker pull --quiet "$(env_value IMAGE_REPOSITORY_API):$tag" >/dev/null
  docker pull --quiet "$(env_value IMAGE_REPOSITORY_WORKER):$tag" >/dev/null
}

start_scanner() {
  compose up --detach --wait --wait-timeout "$SCANNER_WAIT_TIMEOUT_SECONDS" clamav
}

render_scale_arguments() {
  if [[ "$(optional_env_value RENDER_ON_ECS)" == "true" ]]; then
    printf '%s\n' --scale worker-render=0
  fi
}

start_services() {
  local scale_arguments
  mapfile -t scale_arguments < <(render_scale_arguments)
  start_scanner && compose up --detach --remove-orphans --wait --wait-timeout "$WAIT_TIMEOUT_SECONDS" "${scale_arguments[@]}"
}

api_is_ready() {
  compose exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=5)" >/dev/null 2>&1
}

wait_until_ready() {
  local attempt
  for ((attempt = 1; attempt <= READY_ATTEMPTS; attempt++)); do
    if api_is_ready; then
      return 0
    fi
    log "api is not ready yet (attempt $attempt of $READY_ATTEMPTS)"
    sleep "$READY_DELAY_SECONDS"
  done
  return 1
}

roll_back() {
  local failed_tag="$1"
  local previous_tag="$2"
  local previous_release="$3"
  local restarted="$4"
  local restored=no
  if restore_environment; then
    restored=yes
  fi
  if [[ -z "$previous_tag" || "$previous_tag" == "$failed_tag" ]]; then
    if [[ "$restarted" == "restarted" && "$restored" == "yes" ]]; then
      log "restarting $failed_tag with the previous environment"
      if start_services; then
        log "restart of $failed_tag with the previous environment succeeded"
      else
        log "restart of $failed_tag with the previous environment failed; check docker compose ps and logs"
      fi
    else
      log "no previous tag to roll back to; services are left as they are"
    fi
    return
  fi
  write_images_env "$previous_tag" "$previous_release"
  if [[ "$restarted" != "restarted" ]]; then
    log "no service was restarted; they keep running $previous_tag with the previous environment"
    return
  fi
  log "rolling back from $failed_tag to $previous_tag"
  if pull_images "$previous_tag" && start_services; then
    log "rollback to $previous_tag succeeded"
  else
    log "rollback to $previous_tag failed; check docker compose ps and logs"
  fi
}

prepare_step() {
  local description="$1"
  local failure="$2"
  shift 2
  log "$description"
  if ! compose run --rm --no-deps migrate "$@"; then
    log "$failure"
    roll_back "$tag" "$previous_tag" "$previous_release" not-restarted
    die "deployment of $tag failed $failure"
  fi
}

main() {
  if [[ $# -lt 1 || $# -gt 2 || "$1" == "-h" || "$1" == "--help" ]]; then
    usage
    [[ $# -eq 1 ]] && exit 0
    exit 2
  fi
  local tag="$1"
  [[ "$tag" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ ]] || die "invalid image tag: $tag"
  local release="${2:-$(default_release "$tag")}"
  [[ "$release" =~ $RELEASE_PATTERN ]] || die "invalid release version: $release"

  mkdir -p "$STATE_DIR" "$LOG_DIR"
  exec > >(tee -a "$LOG_FILE") 2>&1
  exec 9>"$LOCK_FILE"
  flock --nonblock 9 || die "another deployment holds $LOCK_FILE"

  trap finish EXIT
  read_migration_url
  exec </dev/null

  load_instance_environment
  log "deploying $tag to $MOTIONILE_ENVIRONMENT"

  snapshot_environment
  if ! "$script_dir/render-env.sh"; then
    die "could not render $ENV_FILE; nothing was changed"
  fi
  registry_login

  local previous_tag=""
  [[ -f "$CURRENT_TAG_FILE" ]] && previous_tag=$(<"$CURRENT_TAG_FILE")
  local previous_release
  previous_release=$(default_release "$previous_tag")
  [[ -f "$CURRENT_RELEASE_FILE" ]] && previous_release=$(<"$CURRENT_RELEASE_FILE")

  if ! pull_images "$tag"; then
    die "could not pull images tagged $tag; nothing was changed"
  fi
  write_images_env "$tag" "$release"

  prepare_step "running database migrations" "during migrations"
  prepare_step "granting the runtime database role its privileges" \
    "while granting the runtime database role" python -m motionile.scripts.database_roles apply
  prepare_step "syncing system prompts" "while syncing system prompts" python -m motionile.scripts.seed_prompts
  prepare_step "syncing system skills" "while syncing system skills" python -m motionile.scripts.seed_skills
  prepare_step "syncing platform specifications" "while syncing platform specifications" \
    python -m motionile.scripts.seed_platform_specs
  prepare_step "syncing brand fonts" "while syncing brand fonts" python -m motionile.scripts.seed_brand_fonts
  prepare_step "syncing runtime assets" "while syncing runtime assets" python -m motionile.scripts.seed_runtime_assets
  forget_migration_env

  log "starting services and waiting up to ${WAIT_TIMEOUT_SECONDS}s for health checks"
  if ! start_services || ! wait_until_ready; then
    compose ps --all || true
    roll_back "$tag" "$previous_tag" "$previous_release" restarted
    die "deployment of $tag failed health checks"
  fi

  rm -f "$PREVIOUS_ENV_FILE"
  environment_committed=yes
  if [[ -n "$previous_tag" && "$previous_tag" != "$tag" ]]; then
    printf '%s\n' "$previous_tag" >"$PREVIOUS_TAG_FILE"
    printf '%s\n' "$previous_release" >"$PREVIOUS_RELEASE_FILE"
  fi
  printf '%s\n' "$tag" >"$CURRENT_TAG_FILE"
  printf '%s\n' "$release" >"$CURRENT_RELEASE_FILE"
  log "deployed $tag as release $release"

  log "pruning images unused for more than 24 hours"
  docker image prune --all --force --filter "until=24h" >/dev/null || log "image pruning failed; continuing"
}

main "$@"

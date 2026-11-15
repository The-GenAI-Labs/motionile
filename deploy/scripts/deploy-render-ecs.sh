#!/usr/bin/env bash
set -euo pipefail

readonly CONTAINER_NAME="worker-render"
readonly RELEASE_PATTERN='^[0-9A-Za-z][0-9A-Za-z.+-]{0,63}$'
readonly IMAGE_PATTERN='^[a-z0-9.-]+(:[0-9]+)?(/[a-z0-9._-]+)+:[A-Za-z0-9][A-Za-z0-9._-]{0,127}$'

log() {
  printf '%s [deploy-render-ecs] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

die() {
  log "ERROR: $*" >&2
  exit 1
}

usage() {
  cat <<USAGE
Usage: deploy-render-ecs.sh <cluster> <service> <task-family> <image> <release-version>

Registers a revision of <task-family> that runs <image> with RELEASE_VERSION set to
<release-version>, keeping every other setting of the latest revision (roles,
secrets, limits, Linux parameters), points <service> at it and waits until the
service is stable. The deployment circuit breaker of the service rolls back a
revision whose tasks fail to start. Needs the AWS CLI and jq, and the deploy role.
USAGE
}

main() {
  if [[ $# -ne 5 || "$1" == "-h" || "$1" == "--help" ]]; then
    usage
    [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]] && exit 0
    exit 2
  fi
  local cluster="$1" service="$2" family="$3" image="$4" release="$5"
  [[ "$image" =~ $IMAGE_PATTERN ]] || die "invalid image reference: $image"
  [[ "$release" =~ $RELEASE_PATTERN ]] || die "invalid release version: $release"
  command -v jq >/dev/null || die "jq is required"

  log "reading the latest revision of $family"
  local current
  current=$(aws ecs describe-task-definition --task-definition "$family" --query taskDefinition --output json)

  local revision
  revision=$(jq --arg container "$CONTAINER_NAME" --arg image "$image" --arg release "$release" '
    if ([.containerDefinitions[] | select(.name == $container)] | length) != 1 then
      error("the task definition has no single \($container) container")
    else . end
    | {
        family,
        taskRoleArn,
        executionRoleArn,
        networkMode,
        requiresCompatibilities,
        cpu,
        memory,
        runtimePlatform,
        placementConstraints,
        volumes,
        containerDefinitions: [
          .containerDefinitions[]
          | if .name == $container then
              .image = $image
              | .environment = ([.environment[] | select(.name != "RELEASE_VERSION")] + [{name: "RELEASE_VERSION", value: $release}] | sort_by(.name))
            else . end
        ]
      }
    | with_entries(select(.value != null and .value != []))
  ' <<<"$current")

  if jq -e '.containerDefinitions[] | select(.privileged == true)' <<<"$revision" >/dev/null; then
    die "refusing to register a privileged render container"
  fi

  log "registering $image as release $release"
  local revision_file task_definition
  revision_file=$(mktemp)
  printf '%s' "$revision" >"$revision_file"
  task_definition=$(aws ecs register-task-definition --cli-input-json "file://$revision_file" --query taskDefinition.taskDefinitionArn --output text)
  rm -f "$revision_file"

  log "updating $service in $cluster to $task_definition"
  aws ecs update-service --cluster "$cluster" --service "$service" --task-definition "$task_definition" --output json >/dev/null

  log "waiting for $service to become stable"
  if ! aws ecs wait services-stable --cluster "$cluster" --services "$service"; then
    die "$service did not become stable; the circuit breaker rolls back failed revisions, check its deployments"
  fi

  local running
  running=$(aws ecs describe-services --cluster "$cluster" --services "$service" --query 'services[0].taskDefinition' --output text)
  [[ "$running" == "$task_definition" ]] || die "$service rolled back to $running"
  log "$service runs $task_definition"
}

main "$@"

#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(cd "$script_dir/../.." && pwd)"
readonly IMAGES=(motionile-api motionile-worker)
readonly REQUIRED_VARIABLES=(TARGET_ENVIRONMENT AWS_REGION ECR_REGISTRY SECURITY_GROUP_ID INSTANCE_ID DEPLOY_HOST API_URL MCP_URL WEB_URL ARTIFACT_BUCKET SOURCE_BRANCH CI_PROJECT_NAME SOURCE_COMMIT CODEBUILD_RESOLVED_SOURCE_VERSION)
readonly PROMPT_GUARD_PARITY_CHECK='import sys; from pathlib import Path; from motionile.core.config import injection_model_problems; problems = injection_model_problems(Path("/opt/models/prompt-guard-2")); print(*problems, sep=chr(10)); sys.exit(1 if problems else 0)'
readonly TRIVY_SCAN_ARGUMENTS=(--scanners vuln --severity "HIGH,CRITICAL" --ignore-unfixed --exit-code 1)
release_work_dir="${RELEASE_WORK_DIR:-/tmp/motionile-release}"
ssh_attempts="${RELEASE_SSH_ATTEMPTS:-12}"
ssh_delay_seconds="${RELEASE_SSH_DELAY_SECONDS:-5}"
ci_build_window="${RELEASE_CI_BUILD_WINDOW:-300}"
image_tag=""
release_version=""

usage() {
  cat <<USAGE
Usage: codebuild-release.sh [cleanup]

Builds and deploys one commit to TARGET_ENVIRONMENT from the motionile-<env>-release
CodeBuild project, which only the motionile-<env>-release pipeline starts after a manual
approval (ADR 0093), as deploy-staging.yml and _deploy.yml do on GitHub Actions:

  1. Revokes every tcp port 22 rule whose description starts with codebuild- left by an
     earlier release, then refuses a checkout other than the approved SOURCE_COMMIT and the
     CODEBUILD_RESOLVED_SOURCE_VERSION, a commit that is not on origin/SOURCE_BRANCH, and a
     commit without a SUCCEEDED build of CI_PROJECT_NAME that GitHub started or that ran the
     project's own buildspec, image, compute type, privileged mode, variables and role. IMAGE_TAG is the commit SHA, RELEASE_VERSION sha-<12 characters>,
     and the only trust record this run may write is the one of IMAGE_TAG.
  2. When neither image tag exists, builds motionile-api (PROMPTGUARD_SOURCE=export, HF_TOKEN
     from SSM as a BuildKit secret) and motionile-worker with the host Docker engine, checks
     the Prompt Guard parity gate, scans both saved images with Trivy, pushes them and writes
     the trust record /motionile-deploy/<env>/images/<sha> with both digests. When both tags
     exist, deploys them only if that record exists and both digests match.
  3. On production, uploads CycloneDX SBOMs of both images to ARTIFACT_BUCKET.
  4. Pins the host key from DEPLOY_SSH_KNOWN_HOSTS, storing it first from the instance console
     output when it is missing, opens port 22 for this build only, uploads deploy/ and pipes the
     tag, the release and DATABASE_MIGRATION_URL to deploy.sh on the instance.
  5. Rolls out the ECS render service when RENDER_ECS_SERVICE is set and checks health and the
     reported version over HTTPS. The Playwright smoke test runs afterwards in its own
     pipeline stage, motionile-<env>-smoke, whose role can only write logs.

Port 22 is revoked and the SSH key deleted on every exit. "cleanup" does only that, for the
buildspec finally block. Secrets are never printed.
USAGE
}

log() {
  printf '%s [release] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

fail() {
  log "ERROR: $*" >&2
  exit 1
}

deploy_parameter() {
  printf '/motionile-deploy/%s/%s' "$TARGET_ENVIRONMENT" "$1"
}

trust_record_parameter() {
  deploy_parameter "images/$image_tag"
}

ssh_config() {
  printf '%s/ssh/config' "$release_work_dir"
}

image_reference() {
  printf '%s/%s/%s:%s' "$ECR_REGISTRY" "$TARGET_ENVIRONMENT" "$1" "$image_tag"
}

image_archive() {
  printf '%s/images/%s.tar' "$release_work_dir" "$1"
}

validate_inputs() {
  local name
  for name in "${REQUIRED_VARIABLES[@]}"; do
    [[ -n "${!name:-}" ]] || fail "$name is not set on the CodeBuild project"
  done
  [[ "$TARGET_ENVIRONMENT" == "staging" || "$TARGET_ENVIRONMENT" == "production" ]] \
    || fail "TARGET_ENVIRONMENT must be staging or production"
  [[ "$DEPLOY_HOST" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || fail "DEPLOY_HOST must be the Elastic IP"
  [[ "$SOURCE_BRANCH" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || fail "SOURCE_BRANCH must be a branch name"
  image_tag=$(git -C "$repository_root" rev-parse HEAD)
  [[ "$image_tag" =~ ^[0-9a-f]{40}$ ]] || fail "the checkout must be a full commit"
  [[ "$CODEBUILD_RESOLVED_SOURCE_VERSION" == "$image_tag" ]] \
    || fail "the checkout is $image_tag but CodeBuild resolved $CODEBUILD_RESOLVED_SOURCE_VERSION"
  [[ "$SOURCE_COMMIT" == "$image_tag" ]] \
    || fail "the checkout is $image_tag but the pipeline approved $SOURCE_COMMIT"
  release_version="sha-${image_tag:0:12}"
}

prepare_work_dir() {
  install -d -m 700 "$release_work_dir"
}

require_commit_on_release_branch() {
  local reference="refs/remotes/origin/$SOURCE_BRANCH"
  if [[ "$(git -C "$repository_root" rev-parse --is-shallow-repository)" == "true" ]]; then
    git -C "$repository_root" fetch --quiet --no-tags --unshallow origin || fail "could not fetch the history of the checkout"
  fi
  git -C "$repository_root" fetch --quiet --no-tags origin "+refs/heads/$SOURCE_BRANCH:$reference" \
    || git -C "$repository_root" rev-parse --verify --quiet "$reference" >/dev/null \
    || fail "could not fetch origin/$SOURCE_BRANCH"
  git -C "$repository_root" merge-base --is-ancestor "$image_tag" "$reference" \
    || fail "$image_tag is not on origin/$SOURCE_BRANCH; only reviewed $SOURCE_BRANCH commits are released"
  log "$image_tag is on origin/$SOURCE_BRANCH"
}

require_ci_success() {
  local project
  project=$(aws codebuild batch-get-projects --region "$AWS_REGION" --names "$CI_PROJECT_NAME" --output json) \
    || fail "could not read the $CI_PROJECT_NAME project"
  jq -e '.projects[0].source | (.buildspec // "") != "" and (.location // "") != ""' <<<"$project" >/dev/null \
    || fail "$CI_PROJECT_NAME has no buildspec or source location"
  local ids
  mapfile -t ids < <(aws codebuild list-builds-for-project \
    --region "$AWS_REGION" \
    --project-name "$CI_PROJECT_NAME" \
    --sort-order DESCENDING \
    --max-items "$ci_build_window" \
    --output json | jq -r '.ids[]')
  local start succeeded
  for ((start = 0; start < ${#ids[@]}; start += 100)); do
    succeeded=$(aws codebuild batch-get-builds \
      --region "$AWS_REGION" \
      --ids "${ids[@]:start:100}" \
      --output json \
      | jq --arg commit "$image_tag" --argjson project "$project" '$project.projects[0].source as $expected | [.builds[]
        | select(.resolvedSourceVersion == $commit and .buildStatus == "SUCCEEDED" and .source.location == $expected.location)
        | select(((.initiator // "") | startswith("GitHub-Hookshot/")) or (
            .source.buildspec == $expected.buildspec
            and .environment.image == $project.projects[0].environment.image
            and .environment.computeType == $project.projects[0].environment.computeType
            and .environment.privilegedMode == $project.projects[0].environment.privilegedMode
            and (.environment.environmentVariables // []) == ($project.projects[0].environment.environmentVariables // [])
            and .serviceRole == $project.projects[0].serviceRole))] | length')
    if ((succeeded > 0)); then
      log "$CI_PROJECT_NAME succeeded for $image_tag"
      return 0
    fi
  done
  fail "$CI_PROJECT_NAME has no SUCCEEDED build of $image_tag among its last $ci_build_window builds that GitHub started or that ran its own buildspec and environment; run CI for it first"
}

read_secure_parameter() {
  local name="$1"
  local destination="$2"
  (
    umask 077
    aws ssm get-parameter \
      --region "$AWS_REGION" \
      --name "$(deploy_parameter "$name")" \
      --with-decryption \
      --output json \
      | jq -j '.Parameter.Value' >"$destination"
  )
}

install_tools() {
  local directory="$release_work_dir/tools"
  "$script_dir/install-build-tools.sh" "$directory" "$@"
  export PATH="$directory/bin:$PATH"
}

ecr_login() {
  aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$ECR_REGISTRY" >/dev/null
}

image_exists() {
  aws ecr describe-images --region "$AWS_REGION" --repository-name "$TARGET_ENVIRONMENT/$1" --image-ids "imageTag=$image_tag" >/dev/null 2>&1
}

image_digest() {
  aws ecr describe-images \
    --region "$AWS_REGION" \
    --repository-name "$TARGET_ENVIRONMENT/$1" \
    --image-ids "imageTag=$image_tag" \
    --query 'imageDetails[0].imageDigest' \
    --output text
}

read_trust_record() {
  aws ssm get-parameter \
    --region "$AWS_REGION" \
    --name "$(trust_record_parameter)" \
    --query Parameter.Value \
    --output text 2>"$release_work_dir/trust-record-error"
}

trust_record_exists() {
  if read_trust_record >/dev/null; then
    return 0
  fi
  grep -q ParameterNotFound "$release_work_dir/trust-record-error" || fail "could not read $(trust_record_parameter)"
  return 1
}

verify_trust_record() {
  local record image recorded current
  record=$(read_trust_record) \
    || fail "$TARGET_ENVIRONMENT images for $image_tag exist without the trust record $(trust_record_parameter); a tag that was not built, gated and scanned by a release is never deployed (docs/runbooks/codebuild-pipeline.md)"
  for image in "${IMAGES[@]}"; do
    recorded=$(jq -r --arg image "$image" '.[$image] // empty' <<<"$record")
    current=$(image_digest "$image")
    [[ "$recorded" =~ ^sha256:[0-9a-f]{64}$ ]] || fail "$(trust_record_parameter) holds no digest for $image"
    [[ "$current" == "$recorded" ]] || fail "$TARGET_ENVIRONMENT/$image:$image_tag is $current but the trust record names $recorded"
  done
  log "both images of $image_tag match the trust record $(trust_record_parameter)"
}

write_trust_record() {
  local api_digest worker_digest
  api_digest=$(image_digest motionile-api)
  worker_digest=$(image_digest motionile-worker)
  [[ "$api_digest" =~ ^sha256:[0-9a-f]{64}$ && "$worker_digest" =~ ^sha256:[0-9a-f]{64}$ ]] \
    || fail "could not read the digests of the pushed images"
  jq -cjn --arg api "$api_digest" --arg worker "$worker_digest" \
    '{"motionile-api": $api, "motionile-worker": $worker}' >"$release_work_dir/trust-record.json"
  aws ssm put-parameter \
    --region "$AWS_REGION" \
    --name "$(trust_record_parameter)" \
    --type String \
    --tier Standard \
    --no-overwrite \
    --value "file://$release_work_dir/trust-record.json" \
    --output text >/dev/null
  log "wrote the trust record $(trust_record_parameter)"
}

check_prompt_guard_parity() {
  docker run --rm --entrypoint python "$1" -c "$PROMPT_GUARD_PARITY_CHECK"
}

scan_image() {
  trivy image --cache-dir "$release_work_dir/trivy-cache" --input "$(image_archive "$1")" "${TRIVY_SCAN_ARGUMENTS[@]}"
}

build_image() {
  local image="$1"
  local target="$2"
  local promptguard="$3"
  local reference
  reference=$(image_reference "$image")
  local secret_arguments=()
  if [[ "$promptguard" == "export" ]]; then
    read_secure_parameter HF_TOKEN "$release_work_dir/hf-token" \
      || fail "could not read $(deploy_parameter HF_TOKEN); upload it with infra/scripts/put-parameters.sh"
    [[ -s "$release_work_dir/hf-token" ]] \
      || fail "$(deploy_parameter HF_TOKEN) is empty; deployed services refuse to start without the Prompt Guard model"
    secret_arguments=(--secret "id=HF_TOKEN,src=$release_work_dir/hf-token")
  fi
  log "building $reference"
  DOCKER_BUILDKIT=1 docker build \
    --file "$repository_root/apps/server/Dockerfile" \
    --target "$target" \
    --build-arg "PROMPTGUARD_SOURCE=$promptguard" \
    "${secret_arguments[@]}" \
    --tag "$reference" \
    "$repository_root/apps/server"
  rm -f "$release_work_dir/hf-token"
  if [[ "$promptguard" == "export" ]]; then
    check_prompt_guard_parity "$reference"
  fi
  install -d -m 700 "$release_work_dir/images"
  docker save --output "$(image_archive "$image")" "$reference"
}

build_gate_and_push() {
  trust_record_exists \
    && fail "$(trust_record_parameter) exists but the images of $image_tag do not; an administrator deletes the record before they are rebuilt (docs/runbooks/codebuild-pipeline.md)"
  build_image motionile-api api export
  build_image motionile-worker worker empty
  local image
  for image in "${IMAGES[@]}"; do
    scan_image "$image"
  done
  for image in "${IMAGES[@]}"; do
    docker push --quiet "$(image_reference "$image")" >/dev/null
    log "pushed $(image_reference "$image")"
  done
  write_trust_record
}

ensure_trusted_images() {
  local present=()
  local image
  for image in "${IMAGES[@]}"; do
    if image_exists "$image"; then
      present+=("$image")
    fi
  done
  case "${#present[@]}" in
    2) verify_trust_record ;;
    0) build_gate_and_push ;;
    *)
      fail "only $TARGET_ENVIRONMENT/${present[0]}:$image_tag exists; an administrator deletes that tag before the release builds both again (docs/runbooks/codebuild-pipeline.md)"
      ;;
  esac
}

generate_sboms() {
  local directory="$release_work_dir/sbom"
  local image file archive digest
  install -d -m 755 "$directory"
  for image in "${IMAGES[@]}"; do
    archive=$(image_archive "$image")
    if [[ ! -f "$archive" ]]; then
      digest=$(image_digest "$image")
      docker pull --quiet "$ECR_REGISTRY/$TARGET_ENVIRONMENT/$image@$digest" >/dev/null
      install -d -m 700 "$release_work_dir/images"
      docker save --output "$archive" "$ECR_REGISTRY/$TARGET_ENVIRONMENT/$image@$digest"
    fi
    file="$image-$release_version.cdx.json"
    trivy image --cache-dir "$release_work_dir/trivy-cache" --input "$archive" --format cyclonedx --output "$directory/$file"
    jq -e '.bomFormat == "CycloneDX" and (.components | length) > 0' "$directory/$file" >/dev/null \
      || fail "the SBOM for $image is empty or not CycloneDX"
    aws s3 cp --only-show-errors "$directory/$file" "s3://$ARTIFACT_BUCKET/sbom/$release_version/$file"
    log "stored s3://$ARTIFACT_BUCKET/sbom/$release_version/$file"
  done
}

revoke_ssh_rule() {
  aws ec2 revoke-security-group-ingress \
    --region "$AWS_REGION" \
    --group-id "$SECURITY_GROUP_ID" \
    --ip-permissions "$(ssh_rule_permissions "$1" "")" \
    >/dev/null
}

ssh_rule_permissions() {
  jq -cn --arg cidr "$1" --arg description "$2" \
    '[{IpProtocol: "tcp", FromPort: 22, ToPort: 22, IpRanges: [{CidrIp: $cidr} + (if $description == "" then {} else {Description: $description} end)]}]'
}

sweep_stale_ssh_rules() {
  local rules cidr description
  rules=$(aws ec2 describe-security-group-rules \
    --region "$AWS_REGION" \
    --filters "Name=group-id,Values=$SECURITY_GROUP_ID" \
    --output json) || fail "could not list the rules of $SECURITY_GROUP_ID"
  while IFS=$'\t' read -r cidr description; do
    [[ -n "$cidr" ]] || continue
    revoke_ssh_rule "$cidr" || fail "could not revoke the stale port 22 rule $description for $cidr"
    log "revoked the stale port 22 rule $description for $cidr"
  done < <(jq -r '.SecurityGroupRules[]
    | select((.IsEgress | not) and .IpProtocol == "tcp" and .FromPort == 22 and .ToPort == 22 and ((.Description // "") | startswith("codebuild-")) and .CidrIpv4 != null)
    | [.CidrIpv4, .Description] | @tsv' <<<"$rules")
}

allow_ssh_from_this_build() {
  local build_ip
  build_ip=$(curl --fail --silent --show-error https://checkip.amazonaws.com | tr -d '[:space:]')
  [[ "$build_ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || fail "could not determine the public IP of this build"
  printf '%s\n' "$build_ip" >"$release_work_dir/build-ip"
  aws ec2 authorize-security-group-ingress \
    --region "$AWS_REGION" \
    --group-id "$SECURITY_GROUP_ID" \
    --ip-permissions "$(ssh_rule_permissions "${build_ip}/32" "codebuild-$(date -u +%s)-${CODEBUILD_BUILD_ID:-manual}")" \
    >/dev/null
  log "allowed port 22 for $build_ip"
}

revoke_ssh_ingress() {
  [[ -f "$release_work_dir/build-ip" ]] || return 0
  local build_ip
  build_ip=$(<"$release_work_dir/build-ip")
  if revoke_ssh_rule "${build_ip}/32"; then
    rm -f "$release_work_dir/build-ip"
    log "revoked port 22 for $build_ip"
    return 0
  fi
  log "could not revoke port 22 for $build_ip; the next release and the SSH rule sweeper remove it (docs/runbooks/codebuild-pipeline.md)"
  return 1
}

remove_credentials() {
  rm -rf "$release_work_dir/ssh" "$release_work_dir/hf-token"
}

cleanup() {
  local status=0
  revoke_ssh_ingress || status=1
  remove_credentials
  return "$status"
}

on_exit() {
  local status=$?
  if ! cleanup && ((status == 0)); then
    status=1
  fi
  exit "$status"
}

host_key_from_console_output() {
  aws ec2 get-console-output --region "$AWS_REGION" --instance-id "$INSTANCE_ID" --latest --output text \
    | tr -d '\r' \
    | sed -n '/-----BEGIN SSH HOST KEY KEYS-----/,/-----END SSH HOST KEY KEYS-----/p' \
    | awk '$1 == "ssh-ed25519" { print $1, $2; exit }'
}

pin_host_key() {
  local parameter
  parameter=$(deploy_parameter DEPLOY_SSH_KNOWN_HOSTS)
  local line output host_key
  if output=$(aws ssm get-parameter --region "$AWS_REGION" --name "$parameter" --with-decryption --output json 2>"$release_work_dir/known-hosts-error"); then
    line=$(jq -j '.Parameter.Value' <<<"$output")
  elif grep -q ParameterNotFound "$release_work_dir/known-hosts-error"; then
    host_key=$(host_key_from_console_output)
    [[ -n "$host_key" ]] || fail "the console output of $INSTANCE_ID lists no ssh-ed25519 host key yet; wait for cloud-init to finish and start the release again"
    line="$DEPLOY_HOST $host_key"
    printf '%s' "$line" >"$release_work_dir/known-hosts-value"
    aws ssm put-parameter \
      --region "$AWS_REGION" \
      --name "$parameter" \
      --type SecureString \
      --key-id "alias/motionile-${TARGET_ENVIRONMENT}-deploy-parameters" \
      --tier Standard \
      --no-overwrite \
      --value "file://$release_work_dir/known-hosts-value" \
      --output text >/dev/null
    rm -f "$release_work_dir/known-hosts-value"
    log "pinned the host key of $DEPLOY_HOST from the console output of $INSTANCE_ID in $parameter"
  else
    fail "could not read $parameter"
  fi
  local pattern="^${DEPLOY_HOST//./\\.} ssh-ed25519 AAAA[A-Za-z0-9+/]+=*$"
  [[ "$line" =~ $pattern ]] \
    || fail "$parameter does not hold a '$DEPLOY_HOST ssh-ed25519 <key>' line; an administrator deletes it so the next release pins the key again"
  printf '%s\n' "$line" >"$release_work_dir/ssh/known_hosts"
}

configure_ssh() {
  install -d -m 700 "$release_work_dir/ssh"
  read_secure_parameter DEPLOY_SSH_PRIVATE_KEY "$release_work_dir/ssh/deploy_key" \
    || fail "could not read $(deploy_parameter DEPLOY_SSH_PRIVATE_KEY); create it with ACTION=keys"
  chmod 600 "$release_work_dir/ssh/deploy_key"
  grep -q -- '-----BEGIN OPENSSH PRIVATE KEY-----' "$release_work_dir/ssh/deploy_key" \
    || fail "$(deploy_parameter DEPLOY_SSH_PRIVATE_KEY) is not an OpenSSH private key"
  pin_host_key
  cat >"$(ssh_config)" <<CONFIG
Host motionile-target
  HostName ${DEPLOY_HOST}
  User deploy
  IdentityFile ${release_work_dir}/ssh/deploy_key
  IdentitiesOnly yes
  StrictHostKeyChecking yes
  UserKnownHostsFile ${release_work_dir}/ssh/known_hosts
  GlobalKnownHostsFile /dev/null
  BatchMode yes
  ConnectTimeout 15
  ServerAliveInterval 15
  ServerAliveCountMax 4
CONFIG
  chmod 600 "$(ssh_config)"
  local attempt
  for ((attempt = 1; attempt <= ssh_attempts; attempt++)); do
    if ssh -F "$(ssh_config)" motionile-target true; then
      return 0
    fi
    log "waiting for SSH (attempt $attempt of $ssh_attempts)"
    sleep "$ssh_delay_seconds"
  done
  fail "could not reach $DEPLOY_HOST over SSH"
}

upload_bundle() {
  rsync --archive --compress --delete --chmod=Du=rwx,Dg=rx,Do=,Fu=rw,Fg=r,Fo= --executability \
    -e "ssh -F $(ssh_config)" \
    "$repository_root/deploy/" motionile-target:/srv/motionile/bundle/
}

run_deploy() {
  local migration_url
  migration_url=$(aws ssm get-parameter \
    --region "$AWS_REGION" \
    --name "$(deploy_parameter DATABASE_MIGRATION_URL)" \
    --with-decryption \
    --query Parameter.Value \
    --output text) || fail "could not read $(deploy_parameter DATABASE_MIGRATION_URL)"
  [[ -n "$migration_url" && "$migration_url" != "None" ]] || fail "$(deploy_parameter DATABASE_MIGRATION_URL) is not set"
  printf '%s %s\n%s\n' "$image_tag" "$release_version" "$migration_url" \
    | ssh -F "$(ssh_config)" motionile-target 'read -r tag release && /srv/motionile/bundle/scripts/deploy.sh "$tag" "$release"'
}

roll_out_render_service() {
  [[ -n "${RENDER_ECS_SERVICE:-}" ]] || return 0
  [[ -n "${RENDER_ECS_CLUSTER:-}" && -n "${RENDER_TASK_FAMILY:-}" && -n "${IMAGE_REPOSITORY_WORKER:-}" ]] \
    || fail "RENDER_ECS_SERVICE needs RENDER_ECS_CLUSTER, RENDER_TASK_FAMILY and IMAGE_REPOSITORY_WORKER"
  "$script_dir/deploy-render-ecs.sh" "$RENDER_ECS_CLUSTER" "$RENDER_ECS_SERVICE" "$RENDER_TASK_FAMILY" \
    "$IMAGE_REPOSITORY_WORKER:$image_tag" "$release_version"
}

check_health() {
  curl --fail --silent --show-error --retry 10 --retry-delay 6 --retry-all-errors "$API_URL/health/ready"
  curl --fail --silent --show-error --retry 10 --retry-delay 6 --retry-all-errors "$MCP_URL/health/live"
  local url reported
  for url in "$API_URL" "$MCP_URL"; do
    reported=$(curl --fail --silent --show-error "$url/health/live" | jq -r .version)
    [[ "$reported" == "$release_version" ]] || fail "$url reports release $reported instead of $release_version"
  done
}

main() {
  case "${1:-}" in
    "") ;;
    cleanup)
      cleanup
      return
      ;;
    -h | --help)
      usage
      return 0
      ;;
    *)
      usage
      return 2
      ;;
  esac
  validate_inputs
  prepare_work_dir
  trap on_exit EXIT
  trap 'exit 143' TERM
  trap 'exit 130' INT
  log "releasing $image_tag to $TARGET_ENVIRONMENT as $release_version"
  sweep_stale_ssh_rules
  require_commit_on_release_branch
  require_ci_success
  install_tools trivy
  ecr_login
  ensure_trusted_images
  if [[ "$TARGET_ENVIRONMENT" == "production" ]]; then
    generate_sboms
  fi
  allow_ssh_from_this_build
  configure_ssh
  upload_bundle
  run_deploy
  revoke_ssh_ingress
  remove_credentials
  roll_out_render_service
  check_health
  log "released $image_tag to $TARGET_ENVIRONMENT as $release_version"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi

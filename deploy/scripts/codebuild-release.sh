#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(cd "$script_dir/../.." && pwd)"
readonly TRIVY_IMAGE="aquasec/trivy:0.75.0"
readonly BUILDKIT_IMAGE="moby/buildkit:v0.34.2"
readonly BUILDER_NAME="motionile-release"
readonly REQUIRED_VARIABLES=(TARGET_ENVIRONMENT AWS_REGION ECR_REGISTRY SECURITY_GROUP_ID INSTANCE_ID DEPLOY_HOST API_URL MCP_URL WEB_URL ARTIFACT_BUCKET BUILDCACHE_REPOSITORY)
readonly PROMPT_GUARD_PARITY_CHECK='import sys; from pathlib import Path; from motionile.core.config import injection_model_problems; problems = injection_model_problems(Path("/opt/models/prompt-guard-2")); print(*problems, sep=chr(10)); sys.exit(1 if problems else 0)'
release_work_dir="${RELEASE_WORK_DIR:-/tmp/motionile-release}"
ssh_attempts="${RELEASE_SSH_ATTEMPTS:-12}"
ssh_delay_seconds="${RELEASE_SSH_DELAY_SECONDS:-5}"
image_tag=""
release_version=""

usage() {
  cat <<USAGE
Usage: codebuild-release.sh [cleanup]

Builds and deploys one commit to TARGET_ENVIRONMENT from the CodeBuild release project
(ADR 0093), as deploy-staging.yml and _deploy.yml do on GitHub Actions:

  1. IMAGE_TAG is the resolved commit SHA and RELEASE_VERSION is sha-<first 12 characters>.
  2. Builds motionile-api (PROMPTGUARD_SOURCE=export, HF_TOKEN from SSM as a BuildKit secret)
     and motionile-worker (PROMPTGUARD_SOURCE=empty) only when the tag is missing in ECR, with
     the registry cache in BUILDCACHE_REPOSITORY, checks the Prompt Guard parity gate, scans
     with Trivy and pushes; on production it uploads CycloneDX SBOMs to ARTIFACT_BUCKET.
  3. Pins the host key from DEPLOY_SSH_KNOWN_HOSTS, storing it first from the instance console
     output when it is missing, opens port 22 for this build only, uploads deploy/ and pipes the
     tag, the release and DATABASE_MIGRATION_URL to deploy.sh on the instance.
  4. Rolls out the ECS render service when RENDER_ECS_SERVICE is set, checks health and the
     reported version over HTTPS and runs the Playwright smoke test against WEB_URL.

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

ssh_config() {
  printf '%s/ssh/config' "$release_work_dir"
}

validate_inputs() {
  local name
  for name in "${REQUIRED_VARIABLES[@]}"; do
    [[ -n "${!name:-}" ]] || fail "$name is not set on the CodeBuild project"
  done
  [[ "$TARGET_ENVIRONMENT" == "staging" || "$TARGET_ENVIRONMENT" == "production" ]] \
    || fail "TARGET_ENVIRONMENT must be staging or production"
  [[ "$DEPLOY_HOST" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || fail "DEPLOY_HOST must be the Elastic IP"
  image_tag="${CODEBUILD_RESOLVED_SOURCE_VERSION:-}"
  if [[ -z "$image_tag" ]]; then
    image_tag=$(git -C "$repository_root" rev-parse HEAD)
  fi
  [[ "$image_tag" =~ ^[0-9a-f]{40}$ ]] || fail "the source version must resolve to a full commit SHA"
  release_version="sha-${image_tag:0:12}"
}

prepare_work_dir() {
  install -d -m 700 "$release_work_dir"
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

ecr_login() {
  aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$ECR_REGISTRY" >/dev/null
}

image_exists() {
  aws ecr describe-images --region "$AWS_REGION" --repository-name "$1" --image-ids "imageTag=$image_tag" >/dev/null 2>&1
}

prepare_builder() {
  if ! docker buildx inspect "$BUILDER_NAME" >/dev/null 2>&1; then
    docker buildx create --name "$BUILDER_NAME" --driver docker-container --driver-opt "image=$BUILDKIT_IMAGE" >/dev/null
  fi
  docker buildx inspect --bootstrap "$BUILDER_NAME" >/dev/null
}

check_prompt_guard_parity() {
  docker run --rm --entrypoint python "$1" -c "$PROMPT_GUARD_PARITY_CHECK"
}

scan_image() {
  docker run --rm --volume /var/run/docker.sock:/var/run/docker.sock "$TRIVY_IMAGE" \
    image "$1" --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1
}

build_image() {
  local image="$1"
  local target="$2"
  local promptguard="$3"
  local repository="$TARGET_ENVIRONMENT/$image"
  local reference="$ECR_REGISTRY/$repository:$image_tag"
  local cache="$ECR_REGISTRY/$BUILDCACHE_REPOSITORY:$image"
  if image_exists "$repository"; then
    log "$repository:$image_tag already exists; it is not rebuilt"
    return 0
  fi
  local secret_arguments=()
  if [[ "$promptguard" == "export" ]]; then
    read_secure_parameter HF_TOKEN "$release_work_dir/hf-token" \
      || fail "could not read $(deploy_parameter HF_TOKEN); upload it with infra/scripts/put-parameters.sh"
    [[ -s "$release_work_dir/hf-token" ]] \
      || fail "$(deploy_parameter HF_TOKEN) is empty; deployed services refuse to start without the Prompt Guard model"
    secret_arguments=(--secret "id=HF_TOKEN,src=$release_work_dir/hf-token")
  fi
  prepare_builder
  log "building $reference"
  docker buildx build \
    --builder "$BUILDER_NAME" \
    --file "$repository_root/apps/server/Dockerfile" \
    --target "$target" \
    --build-arg "PROMPTGUARD_SOURCE=$promptguard" \
    "${secret_arguments[@]}" \
    --cache-from "type=registry,ref=$cache" \
    --cache-to "type=registry,ref=$cache,mode=max,image-manifest=true,oci-mediatypes=true" \
    --provenance=false \
    --load \
    --tag "$reference" \
    "$repository_root/apps/server"
  rm -f "$release_work_dir/hf-token"
  if [[ "$promptguard" == "export" ]]; then
    check_prompt_guard_parity "$reference"
  fi
  scan_image "$reference"
  docker push --quiet "$reference" >/dev/null
  log "pushed $reference"
}

check_images_exist() {
  local image
  for image in motionile-api motionile-worker; do
    image_exists "$TARGET_ENVIRONMENT/$image" || fail "$TARGET_ENVIRONMENT/$image:$image_tag does not exist"
  done
}

generate_sboms() {
  local directory="$release_work_dir/sbom"
  local image reference file
  install -d -m 755 "$directory"
  for image in motionile-api motionile-worker; do
    reference="$ECR_REGISTRY/$TARGET_ENVIRONMENT/$image:$image_tag"
    file="$image-$release_version.cdx.json"
    docker pull --quiet "$reference" >/dev/null
    docker run --rm \
      --volume /var/run/docker.sock:/var/run/docker.sock \
      --volume "$directory:/sbom" \
      "$TRIVY_IMAGE" image --format cyclonedx --output "/sbom/$file" "$reference"
    jq -e '.bomFormat == "CycloneDX" and (.components | length) > 0' "$directory/$file" >/dev/null \
      || fail "the SBOM for $image is empty or not CycloneDX"
    aws s3 cp --only-show-errors "$directory/$file" "s3://$ARTIFACT_BUCKET/sbom/$release_version/$file"
    log "stored s3://$ARTIFACT_BUCKET/sbom/$release_version/$file"
  done
}

allow_ssh_from_this_build() {
  local build_ip
  build_ip=$(curl --fail --silent --show-error https://checkip.amazonaws.com | tr -d '[:space:]')
  [[ "$build_ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || fail "could not determine the public IP of this build"
  printf '%s\n' "$build_ip" >"$release_work_dir/build-ip"
  aws ec2 authorize-security-group-ingress \
    --region "$AWS_REGION" \
    --group-id "$SECURITY_GROUP_ID" \
    --ip-permissions "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=${build_ip}/32,Description=codebuild-${CODEBUILD_BUILD_NUMBER:-manual}}]" \
    >/dev/null
  log "allowed port 22 for $build_ip"
}

revoke_ssh_ingress() {
  [[ -f "$release_work_dir/build-ip" ]] || return 0
  local build_ip
  build_ip=$(<"$release_work_dir/build-ip")
  if aws ec2 revoke-security-group-ingress \
    --region "$AWS_REGION" \
    --group-id "$SECURITY_GROUP_ID" \
    --ip-permissions "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=${build_ip}/32}]" \
    >/dev/null; then
    rm -f "$release_work_dir/build-ip"
    log "revoked port 22 for $build_ip"
    return 0
  fi
  log "could not revoke port 22 for $build_ip; remove the rule by hand (docs/runbooks/codebuild-pipeline.md)"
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
      --value "file://$release_work_dir/known-hosts-value" \
      --output text >/dev/null
    rm -f "$release_work_dir/known-hosts-value"
    log "pinned the host key of $DEPLOY_HOST from the console output of $INSTANCE_ID in $parameter"
  else
    fail "could not read $parameter"
  fi
  local pattern="^${DEPLOY_HOST//./\\.} ssh-ed25519 AAAA[A-Za-z0-9+/]+=*$"
  [[ "$line" =~ $pattern ]] \
    || fail "$parameter does not hold a '$DEPLOY_HOST ssh-ed25519 <key>' line; delete it so the next release pins the key again"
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

install_node() {
  local version pnpm_package archive base directory
  version=$(tr -d '[:space:]' <"$repository_root/.node-version")
  [[ "$version" =~ ^24\.[0-9]+\.[0-9]+$ ]] || fail ".node-version must pin a Node.js 24 release"
  pnpm_package=$(jq -r '.packageManager' "$repository_root/package.json")
  [[ "$pnpm_package" =~ ^pnpm@[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "package.json must pin packageManager to pnpm@<version>"
  archive="node-v$version-linux-x64.tar.xz"
  base="https://nodejs.org/dist/v$version"
  directory="$release_work_dir/node"
  install -d -m 755 "$directory"
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --retry 3 --output "$directory/$archive" "$base/$archive"
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --retry 3 --output "$directory/SHASUMS256.txt" "$base/SHASUMS256.txt"
  (cd "$directory" && awk -v name="$archive" '$2 == name' SHASUMS256.txt | sha256sum --check --status) \
    || fail "$archive does not match SHASUMS256.txt of Node.js v$version"
  tar -xJf "$directory/$archive" -C "$directory"
  export PATH="$directory/node-v$version-linux-x64/bin:$PATH"
  npm install --global --no-fund --no-audit "$pnpm_package" >/dev/null
  log "using Node.js $(node --version) and pnpm $(pnpm --version)"
}

run_smoke_test() {
  install_node
  (
    cd "$repository_root"
    export HUSKY=0 CI=true
    pnpm install --frozen-lockfile --filter "@motionile/tests..."
    pnpm --filter @motionile/tests exec playwright install --with-deps chromium
    WEB_BASE_URL="$WEB_URL" pnpm --filter @motionile/tests run smoke
  )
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
  ecr_login
  build_image motionile-api api export
  build_image motionile-worker worker empty
  check_images_exist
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
  run_smoke_test
  log "released $image_tag to $TARGET_ENVIRONMENT as $release_version"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi

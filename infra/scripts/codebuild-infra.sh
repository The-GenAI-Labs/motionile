#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(cd "$script_dir/../.." && pwd)"
readonly catalog="$repository_root/deploy/parameters.csv"
readonly bootstrap_state_key="bootstrap/terraform.tfstate"

usage() {
  cat <<USAGE
Usage: codebuild-infra.sh

Runs one infra/aws stack inside the motionile-infra CodeBuild project (ADR 0093), driven by:

  STACK         bootstrap, staging or production
  ACTION        plan (default), apply or keys
  STATE_BUCKET  OpenTofu state bucket (default motionile-tofu-state-<account>)

bootstrap uses a local state that it downloads from s3://<state bucket>/$bootstrap_state_key
when it exists and uploads again after an apply. An environment initialises the S3 backend,
reads its variables from s3://<state bucket>/config/<env>.tfvars, plans to a file and applies
exactly that plan; after an apply it re-encrypts every deploy-only SecureString still on the
default SSM key with alias/motionile-<env>-deploy-parameters. keys runs generate-keys.sh for
the environment. No private value is ever printed.
USAGE
}

log() {
  printf 'codebuild-infra: %s\n' "$*"
}

fail() {
  printf 'codebuild-infra: error: %s\n' "$*" >&2
  exit 1
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

stack="${STACK:-}"
action="${ACTION:-plan}"
region="${AWS_REGION:-ap-south-1}"
export AWS_REGION="$region"
export TF_IN_AUTOMATION=true
export TF_INPUT=false

case "$stack" in
  bootstrap | staging | production) ;;
  *) fail "STACK must be bootstrap, staging or production, not '$stack'" ;;
esac
case "$action" in
  plan | apply | keys) ;;
  *) fail "ACTION must be plan, apply or keys, not '$action'" ;;
esac
[[ "$action" != "keys" || "$stack" != "bootstrap" ]] || fail "ACTION=keys needs STACK=staging or STACK=production"

umask 077
work_directory=$(mktemp -d)
trap 'rm -rf "$work_directory"' EXIT

state_bucket() {
  if [[ -n "${STATE_BUCKET:-}" ]]; then
    printf '%s' "$STATE_BUCKET"
    return 0
  fi
  local account
  account=$(aws sts get-caller-identity --query Account --output text)
  [[ "$account" =~ ^[0-9]{12}$ ]] || fail "could not determine the AWS account"
  printf 'motionile-tofu-state-%s' "$account"
}

bucket_exists() {
  aws s3api head-bucket --bucket "$1" >/dev/null 2>&1
}

object_exists() {
  aws s3api head-object --bucket "$1" --key "$2" >/dev/null 2>&1
}

save_bootstrap_state() {
  local bucket="$1"
  local state_file="$2"
  [[ -f "$state_file" ]] || return 0
  if bucket_exists "$bucket" && aws s3 cp --only-show-errors "$state_file" "s3://$bucket/$bootstrap_state_key"; then
    log "saved the bootstrap state to s3://$bucket/$bootstrap_state_key"
    return 0
  fi
  log "could not save the bootstrap state to s3://$bucket/$bootstrap_state_key; it holds no secret and follows between the markers, upload it there before the next run"
  printf -- '----- BEGIN BOOTSTRAP STATE -----\n'
  cat "$state_file"
  printf -- '\n----- END BOOTSTRAP STATE -----\n'
  return 1
}

run_bootstrap() {
  local bucket="$1"
  local directory="$repository_root/infra/aws/bootstrap"
  local state_file="$directory/terraform.tfstate"
  rm -f "$state_file"
  if bucket_exists "$bucket" && object_exists "$bucket" "$bootstrap_state_key"; then
    aws s3 cp --only-show-errors "s3://$bucket/$bootstrap_state_key" "$state_file"
    log "using the bootstrap state from s3://$bucket/$bootstrap_state_key"
  else
    log "no bootstrap state at s3://$bucket/$bootstrap_state_key; starting from an empty state"
  fi
  tofu -chdir="$directory" init -input=false -lockfile=readonly
  tofu -chdir="$directory" plan -input=false -out="$work_directory/bootstrap.tfplan"
  if [[ "$action" != "apply" ]]; then
    return 0
  fi
  local status=0
  tofu -chdir="$directory" apply -input=false "$work_directory/bootstrap.tfplan" || status=$?
  save_bootstrap_state "$bucket" "$state_file" || status=1
  if ((status == 0)); then
    tofu -chdir="$directory" output
  fi
  return "$status"
}

reencrypt_deploy_parameters() {
  local environment="$1"
  local alias="alias/motionile-${environment}-deploy-parameters"
  if ! aws kms describe-key --key-id "$alias" >/dev/null 2>&1; then
    log "$alias does not exist yet; deploy-only parameters keep their key"
    return 0
  fi
  local names name parameter description type key_id
  mapfile -t names < <(tail -n +2 "$catalog" | awk -F, '$2 == "deploy" { print $1 }')
  for name in "${names[@]}"; do
    parameter="/motionile-deploy/${environment}/${name}"
    description=$(aws ssm describe-parameters \
      --parameter-filters "Key=Name,Option=Equals,Values=$parameter" \
      --query 'Parameters[0].[Type,KeyId]' \
      --output text)
    read -r type key_id <<<"$description"
    if [[ "$type" != "SecureString" || "$key_id" != "alias/aws/ssm" ]]; then
      continue
    fi
    aws ssm get-parameter --name "$parameter" --with-decryption --output json \
      | jq -j '.Parameter.Value' >"$work_directory/value"
    aws ssm put-parameter \
      --name "$parameter" \
      --type SecureString \
      --key-id "$alias" \
      --tier Standard \
      --overwrite \
      --value "file://$work_directory/value" \
      --output text >/dev/null
    rm -f "$work_directory/value"
    log "re-encrypted $parameter with $alias"
  done
}

run_environment() {
  local bucket="$1"
  local directory="$repository_root/infra/aws/envs/$stack"
  local variables_key="config/$stack.tfvars"
  bucket_exists "$bucket" || fail "the state bucket $bucket does not exist; run STACK=bootstrap ACTION=apply first"
  object_exists "$bucket" "$variables_key" \
    || fail "s3://$bucket/$variables_key is missing; write the $stack variables there first (docs/runbooks/codebuild-pipeline.md)"
  aws s3 cp --only-show-errors "s3://$bucket/$variables_key" "$work_directory/$stack.tfvars"
  tofu -chdir="$directory" init -input=false -lockfile=readonly -backend-config="bucket=$bucket"
  tofu -chdir="$directory" plan -input=false -var-file="$work_directory/$stack.tfvars" -out="$work_directory/$stack.tfplan"
  if [[ "$action" != "apply" ]]; then
    return 0
  fi
  tofu -chdir="$directory" apply -input=false "$work_directory/$stack.tfplan"
  reencrypt_deploy_parameters "$stack"
  tofu -chdir="$directory" output
}

log "STACK=$stack ACTION=$action source ${CODEBUILD_SOURCE_VERSION:-local} at ${CODEBUILD_RESOLVED_SOURCE_VERSION:-unknown}"
if [[ "$action" == "keys" ]]; then
  "$script_dir/generate-keys.sh" "$stack"
  exit 0
fi

command -v tofu >/dev/null || fail "tofu is not installed; run infra/scripts/install-opentofu.sh first"
bucket=$(state_bucket)
if [[ "$stack" == "bootstrap" ]]; then
  run_bootstrap "$bucket"
else
  run_environment "$bucket"
fi

#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(cd "$script_dir/../.." && pwd)"
readonly catalog="$repository_root/deploy/parameters.csv"
readonly bootstrap_state_key="bootstrap/terraform.tfstate"
readonly deploy_key_target="module.environment.module.deploy_parameter_key"
readonly build_directory_name=".terraform/build"
state_upload_attempts="${STATE_UPLOAD_ATTEMPTS:-5}"
state_upload_delay_seconds="${STATE_UPLOAD_DELAY_SECONDS:-10}"

usage() {
  cat <<USAGE
Usage: codebuild-infra.sh plan|apply|seed

Runs one infra/aws stack inside the motionile-infra pipeline (ADR 0093), driven by:

  STACK         bootstrap, staging or production (the pipeline variable)
  ACTION        plan, apply or keys (the pipeline variable)
  STATE_BUCKET  OpenTofu state bucket (default motionile-tofu-state-<account>)

plan   runs in motionile-infra-plan (ReadOnlyAccess). It plans the stack into
       \$PLAN_OUTPUT_DIRECTORY (default plan-output/), the artifact the Apply stage receives,
       together with the Lambda packages OpenTofu built and the stack, action and commit.
       ACTION=keys plans only $deploy_key_target. ACTION=plan stops the pipeline
       execution after this stage, so nothing is applied.
apply  runs in motionile-infra-apply (AdministratorAccess) after the manual approval. It
       applies exactly the saved plan of \$PLAN_DIRECTORY (default \$CODEBUILD_SRC_DIR_PlanOutput)
       and refuses a plan made for another stack, action or commit. After an environment
       apply it re-encrypts any deploy-only SecureString still on the default SSM key by
       deleting it and storing it again under alias/motionile-<env>-deploy-parameters;
       ACTION=keys then runs generate-keys.sh.
seed   plans and applies STACK=bootstrap in one build, only for the one-time seed project.

bootstrap keeps a local state that is downloaded from s3://<state bucket>/$bootstrap_state_key
and uploaded again after an apply, retried, and never printed. No private value is printed.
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
if [[ $# -ne 1 ]]; then
  usage
  exit 2
fi
mode="$1"
case "$mode" in
  plan | apply | seed) ;;
  *)
    usage
    exit 2
    ;;
esac

stack="${STACK:-}"
action="${ACTION:-}"
if [[ "$mode" == "seed" ]]; then
  stack="${STACK:-bootstrap}"
  action="apply"
fi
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
[[ "$mode" != "seed" || "$stack" == "bootstrap" ]] || fail "seed applies only STACK=bootstrap"

umask 077
work_directory=$(mktemp -d)
trap 'rm -rf "$work_directory"' EXIT

stack_directory() {
  if [[ "$stack" == "bootstrap" ]]; then
    printf '%s/infra/aws/bootstrap' "$repository_root"
  else
    printf '%s/infra/aws/envs/%s' "$repository_root" "$stack"
  fi
}

source_commit() {
  local commit
  commit=$(git -C "$repository_root" rev-parse HEAD) || fail "the checkout is not a git repository"
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || fail "the checkout must be a full commit"
  if [[ -n "${SOURCE_COMMIT:-}" && "$SOURCE_COMMIT" != "$commit" ]]; then
    fail "the checkout is $commit but the pipeline source is $SOURCE_COMMIT"
  fi
  printf '%s' "$commit"
}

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

download_bootstrap_state() {
  local bucket="$1"
  local state_file
  state_file="$(stack_directory)/terraform.tfstate"
  rm -f "$state_file"
  if bucket_exists "$bucket" && object_exists "$bucket" "$bootstrap_state_key"; then
    aws s3 cp --only-show-errors "s3://$bucket/$bootstrap_state_key" "$state_file"
    log "using the bootstrap state from s3://$bucket/$bootstrap_state_key"
  else
    log "no bootstrap state at s3://$bucket/$bootstrap_state_key; starting from an empty state"
  fi
}

save_bootstrap_state() {
  local bucket="$1"
  local state_file
  state_file="$(stack_directory)/terraform.tfstate"
  [[ -f "$state_file" ]] || return 0
  local attempt
  for ((attempt = 1; attempt <= state_upload_attempts; attempt++)); do
    if bucket_exists "$bucket" && aws s3 cp --only-show-errors "$state_file" "s3://$bucket/$bootstrap_state_key" 2>/dev/null; then
      log "saved the bootstrap state to s3://$bucket/$bootstrap_state_key"
      return 0
    fi
    log "could not save the bootstrap state (attempt $attempt of $state_upload_attempts)"
    ((attempt == state_upload_attempts)) || sleep "$state_upload_delay_seconds"
  done
  log "the bootstrap state was not saved to s3://$bucket/$bootstrap_state_key; the next run starts from the previously saved state, so import what this apply created (docs/runbooks/codebuild-pipeline.md)"
  return 1
}

initialise() {
  local bucket="$1"
  local directory
  directory="$(stack_directory)"
  if [[ "$stack" == "bootstrap" ]]; then
    tofu -chdir="$directory" init -input=false -lockfile=readonly
  else
    tofu -chdir="$directory" init -input=false -lockfile=readonly -backend-config="bucket=$bucket"
  fi
}

plan_stack() {
  local bucket="$1"
  local plan_file="$2"
  local directory
  directory="$(stack_directory)"
  if [[ "$stack" == "bootstrap" ]]; then
    download_bootstrap_state "$bucket"
    initialise "$bucket"
    tofu -chdir="$directory" plan -input=false -out="$plan_file"
    return 0
  fi
  local variables_key="config/$stack.tfvars"
  bucket_exists "$bucket" || fail "the state bucket $bucket does not exist; seed the bootstrap stack first"
  object_exists "$bucket" "$variables_key" \
    || fail "s3://$bucket/$variables_key is missing; write the $stack variables there first (docs/runbooks/codebuild-pipeline.md)"
  aws s3 cp --only-show-errors "s3://$bucket/$variables_key" "$work_directory/$stack.tfvars"
  initialise "$bucket"
  local target_arguments=()
  if [[ "$action" == "keys" ]]; then
    target_arguments=(-target="$deploy_key_target")
  fi
  tofu -chdir="$directory" plan -input=false -var-file="$work_directory/$stack.tfvars" "${target_arguments[@]}" -out="$plan_file"
}

reencrypt_deploy_parameters() {
  local environment="$1"
  local alias="alias/motionile-${environment}-deploy-parameters"
  if ! aws kms describe-key --key-id "$alias" >/dev/null 2>&1; then
    log "$alias does not exist yet; deploy-only parameters keep their key"
    return 0
  fi
  local names name parameter description type key_id attempt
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
    [[ -s "$work_directory/value" ]] || fail "could not read $parameter to re-encrypt it"
    aws ssm delete-parameter --name "$parameter" >/dev/null
    for ((attempt = 1; attempt <= 3; attempt++)); do
      if aws ssm put-parameter \
        --name "$parameter" \
        --type SecureString \
        --key-id "$alias" \
        --tier Standard \
        --value "file://$work_directory/value" \
        --output text >/dev/null; then
        break
      fi
      ((attempt < 3)) || {
        rm -f "$work_directory/value"
        fail "deleted $parameter but could not store it again under $alias; upload it again (docs/runbooks/codebuild-pipeline.md)"
      }
      sleep "$state_upload_delay_seconds"
    done
    rm -f "$work_directory/value"
    log "re-encrypted $parameter with $alias, leaving no version under alias/aws/ssm"
  done
}

plan_value() {
  awk -F= -v key="$2" '$1 == key { print substr($0, length(key) + 2); exit }' "$1/plan.env"
}

stop_after_plan() {
  [[ -n "${PIPELINE_NAME:-}" && -n "${PIPELINE_EXECUTION_ID:-}" ]] \
    || fail "ACTION=plan needs PIPELINE_NAME and PIPELINE_EXECUTION_ID to stop the pipeline after the Plan stage"
  aws codepipeline stop-pipeline-execution \
    --pipeline-name "$PIPELINE_NAME" \
    --pipeline-execution-id "$PIPELINE_EXECUTION_ID" \
    --reason "ACTION=plan ends after the Plan stage; nothing is applied" \
    --output text >/dev/null
  log "ACTION=plan: stopped execution $PIPELINE_EXECUTION_ID of $PIPELINE_NAME after the Plan stage"
}

run_plan() {
  local bucket="$1"
  local commit="$2"
  local output="${PLAN_OUTPUT_DIRECTORY:-$repository_root/plan-output}"
  local directory
  directory="$(stack_directory)"
  rm -rf "$output"
  install -d "$output"
  plan_stack "$bucket" "$output/plan.tfplan"
  if [[ -d "$directory/$build_directory_name" ]]; then
    install -d "$output/build"
    cp -R "$directory/$build_directory_name/." "$output/build/"
  fi
  printf 'STACK=%s\nACTION=%s\nCOMMIT=%s\n' "$stack" "$action" "$commit" >"$output/plan.env"
  log "saved the $action plan of $stack at $commit"
  if [[ "$action" == "plan" ]]; then
    stop_after_plan
  fi
}

apply_saved_plan() {
  local bucket="$1"
  local plan_file="$2"
  local directory
  directory="$(stack_directory)"
  local status=0
  tofu -chdir="$directory" apply -input=false "$plan_file" || status=$?
  if [[ "$stack" == "bootstrap" ]]; then
    save_bootstrap_state "$bucket" || status=1
  fi
  return "$status"
}

run_apply() {
  local bucket="$1"
  local commit="$2"
  local plan_directory="${PLAN_DIRECTORY:-${CODEBUILD_SRC_DIR_PlanOutput:-}}"
  [[ -n "$plan_directory" && -f "$plan_directory/plan.env" && -f "$plan_directory/plan.tfplan" ]] \
    || fail "no saved plan in '${plan_directory}'; the Apply stage applies only the PlanOutput artifact"
  [[ "$action" != "plan" ]] || fail "ACTION=plan never applies"
  local planned expected
  for planned in STACK ACTION COMMIT; do
    case "$planned" in
      STACK) expected="$stack" ;;
      ACTION) expected="$action" ;;
      COMMIT) expected="$commit" ;;
    esac
    [[ "$(plan_value "$plan_directory" "$planned")" == "$expected" ]] \
      || fail "the saved plan was made for $planned=$(plan_value "$plan_directory" "$planned"), not $expected"
  done
  local directory
  directory="$(stack_directory)"
  if [[ "$stack" == "bootstrap" ]]; then
    download_bootstrap_state "$bucket"
  fi
  initialise "$bucket"
  if [[ -d "$plan_directory/build" ]]; then
    install -d "$directory/$build_directory_name"
    cp -R "$plan_directory/build/." "$directory/$build_directory_name/"
  fi
  apply_saved_plan "$bucket" "$plan_directory/plan.tfplan"
  if [[ "$stack" != "bootstrap" ]]; then
    reencrypt_deploy_parameters "$stack"
  fi
  if [[ "$action" == "keys" ]]; then
    "$script_dir/generate-keys.sh" "$stack"
    return 0
  fi
  tofu -chdir="$directory" output
}

run_seed() {
  local bucket="$1"
  local plan_file="$work_directory/bootstrap.tfplan"
  plan_stack "$bucket" "$plan_file"
  apply_saved_plan "$bucket" "$plan_file"
  tofu -chdir="$(stack_directory)" output
}

command -v tofu >/dev/null || fail "tofu is not installed; run infra/scripts/install-opentofu.sh first"
commit=$(source_commit)
log "$mode STACK=$stack ACTION=$action at $commit"
bucket=$(state_bucket)
case "$mode" in
  plan) run_plan "$bucket" "$commit" ;;
  apply) run_apply "$bucket" "$commit" ;;
  seed) run_seed "$bucket" ;;
esac

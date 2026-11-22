#!/usr/bin/env bash
set -euo pipefail

region="${AWS_REGION:-ap-south-1}"

usage() {
  cat <<USAGE
Usage: generate-keys.sh <staging|production>

Creates the key pairs an environment needs before its first apply, in SSM, and never
overwrites one that exists:

  /motionile-deploy/<env>/DEPLOY_SSH_PRIVATE_KEY     SecureString, ed25519 deploy key
  /motionile-deploy/<env>/DEPLOY_SSH_PUBLIC_KEY      String, its public half
  /motionile/<env>/CLOUDFRONT_PRIVATE_KEY            SecureString, RSA 2048, base64 on one line
  /motionile-deploy/<env>/CLOUDFRONT_PUBLIC_KEY_PEM  String, its PEM public key

The deploy private key is encrypted with alias/motionile-<env>-deploy-parameters, and the
script refuses to run until that key exists, so a deploy key never has a version under the
default SSM key; ACTION=keys of the motionile-infra pipeline creates it with a targeted apply
first. CLOUDFRONT_PRIVATE_KEY is an owner parameter the instance reads, so it keeps the
default SSM key. A public half that is missing is derived again from its
private key when that key can still be read. Private values are never printed; the public
values are printed at the end for config/<env>.tfvars.

Environment: AWS_REGION (default ap-south-1), AWS_PROFILE as usual for the AWS CLI.
USAGE
}

log() {
  printf 'generate-keys: %s\n' "$*"
}

fail() {
  printf 'generate-keys: error: %s\n' "$*" >&2
  exit 1
}

if [[ $# -eq 1 && ("$1" == "-h" || "$1" == "--help") ]]; then
  usage
  exit 0
fi
if [[ $# -ne 1 ]]; then
  usage
  exit 2
fi

environment="$1"
[[ "$environment" == "staging" || "$environment" == "production" ]] || fail "environment must be staging or production"
for tool in aws jq ssh-keygen openssl base64; do
  command -v "$tool" >/dev/null || fail "$tool is required"
done

readonly deploy_path="/motionile-deploy/${environment}"
readonly owner_path="/motionile/${environment}"
readonly deploy_key_alias="alias/motionile-${environment}-deploy-parameters"

umask 077
work_directory=$(mktemp -d)
trap 'rm -rf "$work_directory"' EXIT

parameter_state() {
  local name="$1"
  if aws ssm get-parameter --region "$region" --name "$name" --query Parameter.Name --output text >/dev/null 2>"$work_directory/lookup-error"; then
    printf 'present'
    return 0
  fi
  if grep -q ParameterNotFound "$work_directory/lookup-error"; then
    printf 'missing'
    return 0
  fi
  printf 'unknown'
}

aws kms describe-key --region "$region" --key-id "$deploy_key_alias" >/dev/null 2>&1 \
  || fail "$deploy_key_alias does not exist; run ACTION=keys of the motionile-infra pipeline, which creates it before generating keys"
readonly deploy_key_arguments=(--key-id "$deploy_key_alias")

store() {
  local name="$1"
  local type="$2"
  local value_file="$3"
  shift 3
  aws ssm put-parameter \
    --region "$region" \
    --name "$name" \
    --type "$type" \
    "$@" \
    --tier Standard \
    --value "file://$value_file" \
    --output text >/dev/null
  log "stored $name ($type)"
}

read_value() {
  aws ssm get-parameter --region "$region" --name "$1" --with-decryption --output json 2>/dev/null \
    | jq -j '.Parameter.Value' >"$2"
}

single_line() {
  tr -d '\n' <"$1" >"$2"
}

ensure_deploy_ssh_key() {
  local private="$deploy_path/DEPLOY_SSH_PRIVATE_KEY"
  local public="$deploy_path/DEPLOY_SSH_PUBLIC_KEY"
  local key="$work_directory/deploy_key"
  local private_state public_state
  private_state=$(parameter_state "$private")
  public_state=$(parameter_state "$public")
  case "$private_state/$public_state" in
    present/present)
      log "keeping $private and $public"
      ;;
    missing/missing)
      ssh-keygen -q -t ed25519 -N '' -C "motionile-${environment}-deploy" -f "$key"
      store "$private" SecureString "$key" "${deploy_key_arguments[@]}"
      single_line "$key.pub" "$key.pub.line"
      store "$public" String "$key.pub.line"
      ;;
    present/missing)
      read_value "$private" "$key" || fail "$public is missing and $private cannot be read to derive it; delete $private before any instance trusts it, then run again"
      chmod 600 "$key"
      ssh-keygen -y -f "$key" >"$key.pub" || fail "$private is not a usable OpenSSH private key"
      single_line "$key.pub" "$key.pub.line"
      store "$public" String "$key.pub.line"
      ;;
    missing/present)
      fail "$public exists without $private; delete $public, then run again and update ci_ssh_public_key"
      ;;
    *)
      fail "could not look up $private or $public"
      ;;
  esac
}

ensure_cloudfront_key() {
  local private="$owner_path/CLOUDFRONT_PRIVATE_KEY"
  local public="$deploy_path/CLOUDFRONT_PUBLIC_KEY_PEM"
  local key="$work_directory/cloudfront"
  local private_state public_state
  private_state=$(parameter_state "$private")
  public_state=$(parameter_state "$public")
  case "$private_state/$public_state" in
    present/present)
      log "keeping $private and $public"
      ;;
    missing/missing)
      openssl genrsa -out "$key.pem" 2048 2>/dev/null
      openssl rsa -in "$key.pem" -pubout -out "$key.public.pem" 2>/dev/null
      base64 -w0 "$key.pem" >"$key.b64"
      store "$private" SecureString "$key.b64"
      store "$public" String "$key.public.pem"
      ;;
    present/missing)
      read_value "$private" "$key.b64" || fail "$public is missing and $private cannot be read to derive it"
      base64 -d "$key.b64" >"$key.pem" || fail "$private is not base64"
      openssl rsa -in "$key.pem" -pubout -out "$key.public.pem" 2>/dev/null || fail "$private is not an RSA private key"
      store "$public" String "$key.public.pem"
      ;;
    missing/present)
      fail "$public exists without $private; delete $public, then run again and update cloudfront_public_keys"
      ;;
    *)
      fail "could not look up $private or $public"
      ;;
  esac
}

print_public_values() {
  local ssh_public pem
  ssh_public=$(aws ssm get-parameter --region "$region" --name "$deploy_path/DEPLOY_SSH_PUBLIC_KEY" --query Parameter.Value --output text)
  pem=$(aws ssm get-parameter --region "$region" --name "$deploy_path/CLOUDFRONT_PUBLIC_KEY_PEM" --query Parameter.Value --output text)
  log "public values for config/${environment}.tfvars:"
  printf 'ci_ssh_public_key = "%s"\n' "$ssh_public"
  printf 'cloudfront_active_key = "initial"\n'
  printf 'cloudfront_public_keys = {\n  initial = <<-EOT\n'
  local pem_line
  while IFS= read -r pem_line; do
    printf '  %s\n' "$pem_line"
  done <<<"$pem"
  printf '  EOT\n}\n'
}

ensure_deploy_ssh_key
ensure_cloudfront_key
print_public_values

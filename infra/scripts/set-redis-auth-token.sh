#!/usr/bin/env bash
set -euo pipefail

region="${AWS_REGION:-ap-south-1}"

usage() {
  cat <<USAGE
Usage: set-redis-auth-token.sh <staging|production> <replication-group-id> <rotate|set>

Applies /motionile/<environment>/REDIS_AUTH_TOKEN, a SecureString uploaded with
put-parameters.sh, to the ElastiCache replication group (the cache_replication_group_id
output). The token is read from SSM into a private temporary file and passed with
--cli-input-json, so it never appears on a command line, in output or in OpenTofu state.

  rotate  adds the token; the cache accepts it alongside the previous token, or
          alongside unauthenticated connections when it had none
  set     makes the token the only one accepted; run it once every process uses it

Waits until the replication group is available again. See docs/runbooks/scale-out.md.
Environment: AWS_REGION (default ap-south-1), AWS_PROFILE as usual for the AWS CLI.
USAGE
}

fail() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

if [[ $# -eq 1 && ("$1" == "-h" || "$1" == "--help") ]]; then
  usage
  exit 0
fi
if [[ $# -ne 3 ]]; then
  usage
  exit 2
fi

environment="$1"
replication_group="$2"
strategy="$3"
[[ "$environment" == "staging" || "$environment" == "production" ]] || fail "environment must be staging or production"
[[ "$replication_group" =~ ^[a-z][a-z0-9-]{0,39}$ ]] || fail "invalid replication group ID: $replication_group"
case "$strategy" in
  rotate) update_strategy=ROTATE ;;
  set) update_strategy=SET ;;
  *) fail "strategy must be rotate or set" ;;
esac
command -v aws >/dev/null || fail "the AWS CLI v2 is required"
command -v jq >/dev/null || fail "jq is required"

umask 077
work_directory=$(mktemp -d)
trap 'rm -rf "$work_directory"' EXIT

aws ssm get-parameter \
  --region "$region" \
  --name "/motionile/${environment}/REDIS_AUTH_TOKEN" \
  --with-decryption \
  --query Parameter.Value \
  --output text >"$work_directory/token" || fail "could not read /motionile/${environment}/REDIS_AUTH_TOKEN"

token_length=$(tr -d '\n' <"$work_directory/token" | wc -c)
((token_length >= 16 && token_length <= 128)) || fail "REDIS_AUTH_TOKEN must be 16 to 128 characters"

jq --null-input \
  --arg group "$replication_group" \
  --arg strategy "$update_strategy" \
  --rawfile token "$work_directory/token" \
  '{ReplicationGroupId: $group, AuthToken: ($token | rtrimstr("\n")), AuthTokenUpdateStrategy: $strategy, ApplyImmediately: true}' \
  >"$work_directory/request.json"

aws elasticache modify-replication-group \
  --region "$region" \
  --cli-input-json "file://$work_directory/request.json" \
  --output text --query ReplicationGroup.Status >/dev/null
printf 'applied the AUTH token to %s with %s; waiting until it is available\n' "$replication_group" "$update_strategy"

aws elasticache wait replication-group-available --region "$region" --replication-group-id "$replication_group"
printf '%s is available\n' "$replication_group"

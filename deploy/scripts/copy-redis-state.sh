#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$script_dir/lib.sh"
export LOG_SCOPE=copy-redis-state

readonly TARGET_PATTERN='^rediss://[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?:[0-9]{1,5}/[0-9]{1,2}$'

usage() {
  cat <<USAGE
Usage: copy-redis-state.sh --target <rediss://host:port/db> [--token-file <path>|-]

Copies the security state from the Compose redis service to the managed cache at --target
(the REDIS_URL infrastructure parameter): session-family revocations, MCP grant, token and
API key deny keys, account limits, password lockouts and failure counters, multi-factor
counters and tickets, and rate-limit windows. Each key keeps its remaining time to live and
a key the target already has is never overwritten, so the copy can run again after the
cut-over. The connection to the target uses TLS with certificate verification.

The target AUTH token is read from --token-file, from standard input with --token-file -,
or by default from the SSM parameter /motionile/<environment>/REDIS_AUTH_TOKEN. It is never
passed on a command line. Only the number of keys per namespace is logged.
See docs/runbooks/scale-out.md.
USAGE
}

read_token() {
  local token_file="$1" destination="$2"
  if [[ "$token_file" == "-" ]]; then
    cat >"$destination"
  elif [[ -n "$token_file" ]]; then
    [[ -r "$token_file" ]] || die "cannot read the token file $token_file"
    cat -- "$token_file" >"$destination"
  else
    aws ssm get-parameter \
      --region "$AWS_REGION" \
      --name "/motionile/${MOTIONILE_ENVIRONMENT}/REDIS_AUTH_TOKEN" \
      --with-decryption \
      --query Parameter.Value \
      --output text >"$destination" || die "could not read /motionile/${MOTIONILE_ENVIRONMENT}/REDIS_AUTH_TOKEN"
  fi
  local token_length
  token_length=$(tr -d '\r\n' <"$destination" | wc -c)
  ((token_length >= 16 && token_length <= 128)) || die "the AUTH token must be 16 to 128 characters"
}

main() {
  local target="" token_file=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      -h | --help)
        usage
        exit 0
        ;;
      --target)
        [[ $# -ge 2 ]] || die "--target needs a value"
        target="$2"
        shift 2
        ;;
      --token-file)
        [[ $# -ge 2 ]] || die "--token-file needs a value"
        token_file="$2"
        shift 2
        ;;
      *)
        usage >&2
        exit 2
        ;;
    esac
  done
  [[ -n "$target" ]] || {
    usage >&2
    exit 2
  }
  [[ "$target" =~ $TARGET_PATTERN ]] || die "the target must look like rediss://<host>:<port>/<db> without credentials"
  load_instance_environment

  umask 077
  work_dir=$(mktemp -d)
  trap 'rm -rf "$work_dir"' EXIT
  read_token "$token_file" "$work_dir/token"

  local source_password ca_file
  source_password=$(env_value REDIS_PASSWORD)
  ca_file=$(optional_env_value REDIS_CA_CERT_PATH)
  local arguments=(--target-url "$target")
  if [[ -n "$ca_file" ]]; then
    arguments+=(--ca-file "$ca_file")
  fi

  log "copying security state from the Compose redis service to ${target#rediss://}"
  local status=0
  {
    printf '%s\n' "$source_password"
    tr -d '\r\n' <"$work_dir/token"
    printf '\n'
  } | compose run --rm --no-deps -T worker-default python -m motionile.scripts.copy_redis_state "${arguments[@]}" >"$work_dir/report" || status=$?

  local line
  while IFS= read -r line; do
    [[ "$line" =~ ^[a-z_.]+:\ copied=[0-9]+\ present=[0-9]+\ expired=[0-9]+\ without_ttl=[0-9]+\ unsupported=[0-9]+$ ]] && log "$line"
  done <"$work_dir/report"
  ((status == 0)) || die "the copy failed with status $status; run it again, keys already copied are kept"
  log "copied the security state"
}

main "$@"

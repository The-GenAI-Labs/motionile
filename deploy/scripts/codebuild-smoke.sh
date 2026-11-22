#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(cd "$script_dir/../.." && pwd)"
readonly AWS_CREDENTIAL_VARIABLES=(AWS_CONTAINER_CREDENTIALS_RELATIVE_URI AWS_CONTAINER_CREDENTIALS_FULL_URI AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN)
tools_directory="${SMOKE_TOOLS_DIR:-/tmp/motionile-smoke-tools}"

usage() {
  cat <<USAGE
Usage: codebuild-smoke.sh

Runs the Playwright smoke project against WEB_URL in the motionile-<env>-smoke CodeBuild
project, the stage that follows the release in the motionile-<env>-release pipeline
(ADR 0093). The project role can only write its own logs and read the pipeline source, so
the smoke test, its pnpm install and its browser download never run next to the release
role's credentials; every AWS credential variable is also unset for them. Node.js and pnpm
are installed pinned by digest through install-build-tools.sh.
USAGE
}

log() {
  printf '%s [smoke] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

without_aws_credentials() {
  local unset_arguments=()
  local name
  for name in "${AWS_CREDENTIAL_VARIABLES[@]}"; do
    unset_arguments+=(-u "$name")
  done
  env "${unset_arguments[@]}" "$@"
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -ne 0 ]]; then
  usage
  exit 2
fi
[[ "${WEB_URL:-}" =~ ^https://[A-Za-z0-9.-]+(/.*)?$ ]] || {
  log "ERROR: WEB_URL must be the https origin of the web app" >&2
  exit 1
}

without_aws_credentials "$script_dir/install-build-tools.sh" "$tools_directory" node pnpm
export PATH="$tools_directory/bin:$PATH"
cd "$repository_root"
export HUSKY=0 CI=true
log "using Node.js $(without_aws_credentials node --version) and pnpm $(without_aws_credentials pnpm --version)"
without_aws_credentials pnpm install --frozen-lockfile --filter "@motionile/tests..."
without_aws_credentials pnpm --filter @motionile/tests exec playwright install --with-deps chromium
without_aws_credentials WEB_BASE_URL="$WEB_URL" pnpm --filter @motionile/tests run smoke
log "the smoke test passed against $WEB_URL"

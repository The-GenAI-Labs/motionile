#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(cd "$script_dir/../.." && pwd)"
readonly TRIVY_CONFIG_TARGETS=(infra deploy)
tools_directory="${CI_TOOLS_DIR:-/tmp/motionile-ci-tools}"

usage() {
  cat <<USAGE
Usage: codebuild-ci.sh

Runs the checks of the motionile-ci CodeBuild project while GitHub Actions is unavailable
(ADR 0093) on every pull request and on every push to develop and prod: pnpm verify, gitleaks
over the full history and the Trivy configuration scan of infra/ and deploy/ with
.trivyignore.yaml. Node.js, pnpm, uv, gitleaks and Trivy are installed pinned by digest
through install-build-tools.sh. The project has no secrets and its role writes only its logs;
CodeBuild reports the result to GitHub as the commit status of the project.
USAGE
}

log() {
  printf '%s [ci] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -ne 0 ]]; then
  usage
  exit 2
fi

"$script_dir/install-build-tools.sh" "$tools_directory" node pnpm uv gitleaks trivy
export PATH="$tools_directory/bin:$PATH"
export HUSKY=0 CI=true NODE_OPTIONS="${NODE_OPTIONS:---max-old-space-size=4096}"
cd "$repository_root"

log "checking $(git rev-parse HEAD)"
pnpm install --frozen-lockfile
uv sync --frozen --project apps/server
pnpm verify
log "pnpm verify passed"

gitleaks git "$repository_root" --redact --verbose --exit-code 1 --log-opts=--all
log "gitleaks found no secret in the history"

for target in "${TRIVY_CONFIG_TARGETS[@]}"; do
  trivy config --cache-dir "$tools_directory/trivy-cache" --severity HIGH,CRITICAL --exit-code 1 --ignorefile .trivyignore.yaml "$target"
done
log "the Trivy configuration scan passed"

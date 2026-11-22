#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repository_root="$(cd "$script_dir/../.." && pwd)"
readonly NODE_VERSION="24.21.0"
readonly NODE_LINUX_X64_SHA256="6e1db87ef58b8819e5d5402eff1536491b18edd8eb7bee5ef7897876e88dc5ff"
readonly TRIVY_VERSION="0.75.0"
readonly TRIVY_LINUX_64BIT_SHA256="c6e65abddb348e25f10549df887045629cf28cc72453cd1c63acb717316b3f3f"
readonly GITLEAKS_VERSION="8.30.1"
readonly GITLEAKS_LINUX_X64_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
readonly UV_VERSION="0.13.0"
readonly UV_LINUX_X64_SHA256="1468ebd5a5541121837c5a2817b9972ba6090fa6caa3d142620850a47fb75154"

usage() {
  cat <<USAGE
Usage: install-build-tools.sh <install-directory> <tool>...

Installs the CodeBuild tools into <install-directory>/bin, each pinned in this script by
version and SHA-256 (ADR 0093): the archive must match the pinned digest, and the checksum
file of its release must list the same digest.

  node      Node.js ${NODE_VERSION} (linux-x64, nodejs.org), the version of .node-version
  pnpm      pnpm through Corepack, from the packageManager field of package.json, which
            must carry its +sha512 digest; needs node
  trivy     Trivy ${TRIVY_VERSION} (GitHub release)
  gitleaks  gitleaks ${GITLEAKS_VERSION} (GitHub release)
  uv        uv ${UV_VERSION} (GitHub release)

Add <install-directory>/bin to PATH afterwards.
USAGE
}

fail() {
  printf 'install-build-tools: error: %s\n' "$*" >&2
  exit 1
}

log() {
  printf 'install-build-tools: %s\n' "$*"
}

download() {
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --retry 3 --output "$1" "$2"
}

verify() {
  local archive="$1"
  local sums="$2"
  local pin="$3"
  local name listed
  name="$(basename "$archive")"
  listed=$(awk -v name="$name" '$2 == name || $2 == "*" name { print $1 }' "$sums")
  [[ "$listed" == "$pin" ]] || fail "$(basename "$sums") does not list the pinned digest for $name"
  printf '%s  %s\n' "$pin" "$archive" | sha256sum --check --status || fail "$name does not match the pinned digest"
}

install_node() {
  local version archive directory
  version=$(tr -d '[:space:]' <"$repository_root/.node-version")
  [[ "$version" == "$NODE_VERSION" ]] || fail ".node-version is $version but this script pins Node.js $NODE_VERSION"
  archive="node-v${NODE_VERSION}-linux-x64.tar.gz"
  directory="$work_directory/node"
  install -d "$directory"
  download "$directory/$archive" "https://nodejs.org/dist/v${NODE_VERSION}/$archive"
  download "$directory/SHASUMS256.txt" "https://nodejs.org/dist/v${NODE_VERSION}/SHASUMS256.txt"
  verify "$directory/$archive" "$directory/SHASUMS256.txt" "$NODE_LINUX_X64_SHA256"
  rm -rf "$install_directory/node"
  install -d "$install_directory/node"
  tar -xzf "$directory/$archive" -C "$install_directory/node" --strip-components=1
  local tool
  for tool in node npm npx corepack; do
    ln -sf "$install_directory/node/bin/$tool" "$install_directory/bin/$tool"
  done
  log "installed Node.js $("$install_directory/bin/node" --version)"
}

install_pnpm() {
  local package_manager
  [[ -x "$install_directory/bin/corepack" ]] || fail "install node before pnpm"
  package_manager=$(jq -r '.packageManager // empty' "$repository_root/package.json")
  [[ "$package_manager" =~ ^pnpm@[0-9]+\.[0-9]+\.[0-9]+\+sha512\.[0-9a-f]{128}$ ]] \
    || fail "package.json must pin packageManager to pnpm@<version>+sha512.<digest>"
  export COREPACK_ENABLE_DOWNLOAD_PROMPT=0
  export COREPACK_ENABLE_STRICT=1
  "$install_directory/bin/corepack" enable --install-directory "$install_directory/bin" pnpm
  (cd "$repository_root" && PATH="$install_directory/bin:$PATH" pnpm --version >/dev/null)
  log "installed ${package_manager%%+*} through Corepack"
}

install_trivy() {
  local archive="trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz"
  local sums="trivy_${TRIVY_VERSION}_checksums.txt"
  local base="https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}"
  download "$work_directory/$archive" "$base/$archive"
  download "$work_directory/$sums" "$base/$sums"
  verify "$work_directory/$archive" "$work_directory/$sums" "$TRIVY_LINUX_64BIT_SHA256"
  tar -xzf "$work_directory/$archive" -C "$work_directory" trivy
  install -m 0755 "$work_directory/trivy" "$install_directory/bin/trivy"
  log "installed Trivy $TRIVY_VERSION"
}

install_gitleaks() {
  local archive="gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
  local sums="gitleaks_${GITLEAKS_VERSION}_checksums.txt"
  local base="https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}"
  download "$work_directory/$archive" "$base/$archive"
  download "$work_directory/$sums" "$base/$sums"
  verify "$work_directory/$archive" "$work_directory/$sums" "$GITLEAKS_LINUX_X64_SHA256"
  tar -xzf "$work_directory/$archive" -C "$work_directory" gitleaks
  install -m 0755 "$work_directory/gitleaks" "$install_directory/bin/gitleaks"
  log "installed gitleaks $GITLEAKS_VERSION"
}

install_uv() {
  local archive="uv-x86_64-unknown-linux-gnu.tar.gz"
  local base="https://github.com/astral-sh/uv/releases/download/${UV_VERSION}"
  download "$work_directory/$archive" "$base/$archive"
  download "$work_directory/$archive.sha256" "$base/$archive.sha256"
  verify "$work_directory/$archive" "$work_directory/$archive.sha256" "$UV_LINUX_X64_SHA256"
  tar -xzf "$work_directory/$archive" -C "$work_directory"
  install -m 0755 "$work_directory/uv-x86_64-unknown-linux-gnu/uv" "$install_directory/bin/uv"
  install -m 0755 "$work_directory/uv-x86_64-unknown-linux-gnu/uvx" "$install_directory/bin/uvx"
  log "installed uv $UV_VERSION"
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -lt 2 ]]; then
  usage
  exit 2
fi

install -d "$1/bin"
install_directory="$(cd "$1" && pwd)"
shift
[[ "$(uname -s)" == "Linux" && "$(uname -m)" == "x86_64" ]] || fail "only linux x86_64 is pinned"
for command in curl sha256sum tar install jq; do
  command -v "$command" >/dev/null || fail "$command is required"
done
for tool in "$@"; do
  case "$tool" in
    node | pnpm | trivy | gitleaks | uv) ;;
    *) fail "unknown tool '$tool'" ;;
  esac
done

work_directory=$(mktemp -d)
trap 'rm -rf "$work_directory"' EXIT
for tool in "$@"; do
  "install_$tool"
done

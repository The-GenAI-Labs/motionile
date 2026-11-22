#!/usr/bin/env bash
set -euo pipefail

readonly TOFU_VERSION="1.13.1"
readonly TOFU_LINUX_AMD64_SHA256="8ccbc6f8ee21d2827715f3c6e08a9b3e0209b1e62057c05067ef117e047c1a80"
readonly RELEASE_URL="https://github.com/opentofu/opentofu/releases/download/v${TOFU_VERSION}"

usage() {
  cat <<USAGE
Usage: install-opentofu.sh [install-directory]

Downloads OpenTofu ${TOFU_VERSION} for linux_amd64 from the GitHub release, checks that the
release SHA256SUMS lists the digest pinned in this script and that the archive matches it,
and installs tofu into [install-directory] (default /usr/local/bin). The pin changes only
together with the version required by infra/aws (~> 1.13.1).
USAGE
}

fail() {
  printf 'install-opentofu: error: %s\n' "$*" >&2
  exit 1
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi
if [[ $# -gt 1 ]]; then
  usage
  exit 2
fi

install_directory="${1:-/usr/local/bin}"
[[ "$(uname -s)" == "Linux" && "$(uname -m)" == "x86_64" ]] || fail "only linux_amd64 is pinned"
for tool in curl sha256sum unzip install; do
  command -v "$tool" >/dev/null || fail "$tool is required"
done

work_directory=$(mktemp -d)
trap 'rm -rf "$work_directory"' EXIT

archive="tofu_${TOFU_VERSION}_linux_amd64.zip"
sums="tofu_${TOFU_VERSION}_SHA256SUMS"
download() {
  curl --fail --silent --show-error --location --proto '=https' --tlsv1.2 --retry 3 --output "$work_directory/$1" "$RELEASE_URL/$1"
}
download "$archive"
download "$sums"

listed=$(awk -v name="$archive" '$2 == name { print $1 }' "$work_directory/$sums")
[[ "$listed" == "$TOFU_LINUX_AMD64_SHA256" ]] || fail "$sums does not list the pinned digest for $archive"
(cd "$work_directory" && printf '%s  %s\n' "$TOFU_LINUX_AMD64_SHA256" "$archive" | sha256sum --check --status) \
  || fail "$archive does not match the pinned digest"

unzip -q -o "$work_directory/$archive" tofu -d "$work_directory/bin"
install -d "$install_directory"
install -m 0755 "$work_directory/bin/tofu" "$install_directory/tofu"
"$install_directory/tofu" version

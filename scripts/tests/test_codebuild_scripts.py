import base64
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPOSITORY_ROOT / "deploy"
INFRA_SCRIPTS = REPOSITORY_ROOT / "infra" / "scripts"
WORKFLOWS = REPOSITORY_ROOT / ".github" / "workflows"
RELEASE_SCRIPT = DEPLOY_DIR / "scripts" / "codebuild-release.sh"
CI_SCRIPT = DEPLOY_DIR / "scripts" / "codebuild-ci.sh"
INSTALL_BUILD_TOOLS = DEPLOY_DIR / "scripts" / "install-build-tools.sh"
INFRA_SCRIPT = INFRA_SCRIPTS / "codebuild-infra.sh"
GENERATE_KEYS = INFRA_SCRIPTS / "generate-keys.sh"
INSTALL_OPENTOFU = INFRA_SCRIPTS / "install-opentofu.sh"
PUT_PARAMETERS = INFRA_SCRIPTS / "put-parameters.sh"
SWEEPER = REPOSITORY_ROOT / "infra" / "aws" / "modules" / "pipeline" / "files" / "ssh_rule_sweeper.py"
SMOKE_SCRIPT = DEPLOY_DIR / "scripts" / "codebuild-smoke.sh"
BUILDSPEC_DIR = DEPLOY_DIR / "codebuild"
BUILDSPECS = tuple(sorted([*BUILDSPEC_DIR.glob("*.yml"), *BUILDSPEC_DIR.glob("*.yml.tftpl")]))
GATED_BUILDSPECS = tuple(
    BUILDSPEC_DIR / f"{name}.yml.tftpl" for name in ("release", "infra-plan", "infra-apply", "smoke")
)
CODEBUILD_SCRIPTS = (
    RELEASE_SCRIPT,
    CI_SCRIPT,
    SMOKE_SCRIPT,
    INSTALL_BUILD_TOOLS,
    INFRA_SCRIPT,
    GENERATE_KEYS,
    INSTALL_OPENTOFU,
)
BASELINE_MARKER = "deploy/codebuild/release.yml.tftpl"
TEMPLATE_VALUES = {
    "pipeline_name": "motionile-test-pipeline",
    "source_branch": "prod",
    "baseline_marker": BASELINE_MARKER,
    "variables": '    STATE_BUCKET: "motionile-tofu-state-123456789012"\n    WEB_URL: "https://example.com"',
}
INITIATOR_CHECK = 'test "$CODEBUILD_INITIATOR" = "codepipeline/motionile-test-pipeline"'
COMMIT_CHECK = 'test "$(git rev-parse HEAD)" = "$SOURCE_COMMIT"'
DIGEST = "find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum | sha256sum | cut -d' ' -f1"
ANCESTRY_COMMANDS = (
    'if [[ "$(git rev-parse --is-shallow-repository)" == "true" ]]; '
    "then git fetch --quiet --no-tags --unshallow origin; fi",
    'git fetch --quiet --no-tags origin "+refs/heads/prod:refs/remotes/origin/prod" '
    '|| git rev-parse --verify --quiet "refs/remotes/origin/prod"',
    'git merge-base --is-ancestor HEAD "refs/remotes/origin/prod" '
    '|| (echo "refused - HEAD is not on origin/prod" >&2; false)',
    f'test -f "{BASELINE_MARKER}" || (echo "refused - this commit predates the CodePipeline delivery, '
    f'{BASELINE_MARKER} is missing" >&2; false)',
)
COMMIT = "0123456789abcdef0123456789abcdef01234567"
OTHER_COMMIT = "fedcba9876543210fedcba9876543210fedcba98"
RELEASE = "sha-0123456789ab"
REGISTRY = "123456789012.dkr.ecr.ap-south-1.amazonaws.com"
DEPLOY_HOST = "203.0.113.10"
BUILD_IP = "198.51.100.7"
HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHostKeyOfTheInstanceForTests0123456789abcd"
MIGRATION_URL = "postgresql://motionile:owner-secret@db.example/motionile?sslmode=verify-full"
PRIVATE_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nprivate-key-material\n-----END OPENSSH PRIVATE KEY-----\n"
HUGGING_FACE_VALUE = "hf_value-for-tests"
STATE_BUCKET = "motionile-tofu-state-123456789012"
CI_PROJECT = "motionile-ci"
TRUST_RECORD = f"/motionile-deploy/staging/images/{COMMIT}"
SCAN_FLAGS = "--scanners vuln --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1"
CREDENTIAL_VARIABLES = (
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
    "AWS_CONTAINER_CREDENTIALS_FULL_URI",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
)

AWS_STUB = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_LOG"
service="$1"
operation="$2"
shift 2
arguments=("$@")
name="" value="" type="" key_id="" query="" overwrite=no filters="" bucket="" object_key="" repository=""
while (($#)); do
  case "$1" in
    --name) name="$2"; shift ;;
    --value) value="$2"; shift ;;
    --type) type="$2"; shift ;;
    --key-id) key_id="$2"; shift ;;
    --query) query="$2"; shift ;;
    --overwrite) overwrite=yes ;;
    --no-overwrite) overwrite=no ;;
    --parameter-filters) filters="$2"; shift ;;
    --bucket) bucket="$2"; shift ;;
    --key) object_key="$2"; shift ;;
    --repository-name) repository="$2"; shift ;;
  esac
  shift
done
stored() { printf '%s/%s' "$STUB_STORE" "$(printf '%s' "$1" | tr '/' '%')"; }
s3_path() { local location="${1#s3://}"; printf '%s/%s' "$STUB_S3" "$location"; }
flat() { printf '%s' "$1" | tr '/' '_'; }
digest_of() {
  if [[ -f "$STUB_DIR/digest-$(flat "$1")" ]]; then cat "$STUB_DIR/digest-$(flat "$1")"; return; fi
  printf 'sha256:%s' "$(printf '%s' "$1" | sha256sum | cut -c1-64)"
}
case "$service $operation" in
  "ssm get-parameter")
    path=$(stored "$name")
    if [[ ! -f "$path.value" ]]; then
      echo "An error occurred (ParameterNotFound) when calling the GetParameter operation" >&2
      exit 254
    fi
    case "$query" in
      Parameter.Name) printf '%s\n' "$name" ;;
      Parameter.Value) cat "$path.value"; printf '\n' ;;
      *)
        jq -n --arg n "$name" --arg t "$(cat "$path.type")" --rawfile v "$path.value" \
          '{Parameter: {Name: $n, Type: $t, Value: $v}}'
        ;;
    esac
    ;;
  "ssm put-parameter")
    path=$(stored "$name")
    [[ -z "${FAIL_PUT:-}" ]] || exit 254
    if [[ -f "$path.value" && "$overwrite" != "yes" ]]; then
      echo "An error occurred (ParameterAlreadyExists) when calling the PutParameter operation" >&2
      exit 254
    fi
    cp "${value#file://}" "$path.value"
    printf '%s' "$type" > "$path.type"
    : > "$path.key"
    [[ "$type" == "SecureString" ]] && printf '%s' "${key_id:-alias/aws/ssm}" > "$path.key"
    ;;
  "ssm delete-parameter")
    path=$(stored "$name")
    rm -f "$path.value" "$path.type" "$path.key"
    ;;
  "ssm describe-parameters")
    path=$(stored "${filters##*Values=}")
    if [[ -f "$path.value" ]]; then printf '%s\t%s\n' "$(cat "$path.type")" "$(cat "$path.key")"; else echo None; fi
    ;;
  "kms describe-key")
    [[ -n "${STUB_DEPLOY_KEY:-}" ]] || { echo "An error occurred (NotFoundException)" >&2; exit 254; }
    ;;
  "sts get-caller-identity") echo 123456789012 ;;
  "s3api head-bucket") [[ -d "$STUB_S3/$bucket" ]] || exit 254 ;;
  "s3api head-object") [[ -f "$STUB_S3/$bucket/$object_key" ]] || exit 254 ;;
  "s3 cp")
    count=${#arguments[@]}
    source="${arguments[$((count - 2))]}"
    destination="${arguments[$((count - 1))]}"
    [[ "$source" == s3://* ]] && source=$(s3_path "$source")
    if [[ "$destination" == s3://* ]]; then
      [[ -z "${FAIL_S3_UPLOAD:-}" ]] || exit 1
      destination=$(s3_path "$destination")
      bucket_directory="${destination#"$STUB_S3"/}"
      [[ -d "$STUB_S3/${bucket_directory%%/*}" ]] || exit 1
      mkdir -p "$(dirname "$destination")"
    fi
    cp "$source" "$destination"
    ;;
  "ecr get-login-password") echo token ;;
  "ecr describe-images")
    [[ -n "${STUB_IMAGES_EXIST:-}" || -f "$STUB_DIR/pushed-$(flat "$repository")" ]] || exit 254
    [[ "$query" == "imageDetails[0].imageDigest" ]] && digest_of "$repository" && printf '\n'
    ;;
  "ec2 get-console-output") cat "$STUB_CONSOLE" ;;
  "ec2 authorize-security-group-ingress") [[ -z "${FAIL_AUTHORIZE:-}" ]] || exit 254 ;;
  "ec2 describe-security-group-rules")
    if [[ -f "$STUB_DIR/rules.json" ]]; then cat "$STUB_DIR/rules.json"; else echo '{"SecurityGroupRules": []}'; fi
    ;;
  "codebuild batch-get-projects")
    cat "$STUB_DIR/ci-project.json"
    ;;
  "codebuild list-builds-for-project")
    builds="$STUB_DIR/ci-builds.json"
    if [[ -f "$builds" ]]; then jq '{ids: [.[].id]}' "$builds"; else echo '{"ids": []}'; fi
    ;;
  "codebuild batch-get-builds")
    jq '{builds: .}' "$STUB_DIR/ci-builds.json"
    ;;
esac
exit 0
"""

DOCKER_STUB = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_LOG"
case "$1" in
  login) cat >/dev/null ;;
  push)
    reference="${3:-$2}"
    repository="${reference#*/}"
    repository="${repository%%:*}"
    touch "$STUB_DIR/pushed-$(printf '%s' "$repository" | tr '/' '_')"
    ;;
  build)
    for argument in "$@"; do
      case "$argument" in id=HF_TOKEN,src=*) cp "${argument#id=HF_TOKEN,src=}" "$STUB_DIR/secret-seen" ;; esac
    done
    ;;
  save)
    printf 'image archive of %s\n' "${*: -1}" > "$3"
    ;;
esac
exit 0
"""

GIT_STUB = r"""#!/usr/bin/env bash
printf 'git %s\n' "$*" >> "$STUB_LOG"
[[ "$1" == "-C" ]] && shift 2
case "$1" in
  rev-parse)
    case "$2" in
      HEAD) echo "${STUB_HEAD}" ;;
      --is-shallow-repository) echo "${STUB_SHALLOW:-false}" ;;
      --verify) [[ -z "${STUB_NO_REMOTE_REF:-}" ]] || exit 1 ;;
    esac
    ;;
  fetch) [[ -z "${FAIL_FETCH:-}" ]] || exit 1 ;;
  merge-base) [[ -z "${STUB_NOT_ANCESTOR:-}" ]] || exit 1 ;;
esac
exit 0
"""

SSH_STUB = r"""#!/usr/bin/env bash
printf 'ssh %s\n' "$*" >> "$STUB_LOG"
if [[ "${*: -1}" == "true" ]]; then
  [[ -z "${FAIL_SSH:-}" ]] || exit 255
  exit 0
fi
cat > "$STUB_DIR/ssh-stdin"
[[ -z "${FAIL_DEPLOY:-}" ]] || exit 1
exit 0
"""

RSYNC_STUB = r"""#!/usr/bin/env bash
printf 'rsync %s\n' "$*" >> "$STUB_LOG"
[[ -z "${FAIL_RSYNC:-}" ]] || exit 12
exit 0
"""

CURL_STUB = r"""#!/usr/bin/env bash
printf 'curl %s\n' "$*" >> "$STUB_LOG"
url="${*: -1}"
output=""
previous=""
for argument in "$@"; do
  [[ "$previous" == "--output" ]] && output="$argument"
  previous="$argument"
done
case "$url" in
  https://checkip.amazonaws.com) echo "$STUB_BUILD_IP" ;;
  */health/*)
    [[ -z "${FAIL_HEALTH:-}" ]] || exit 22
    printf '{"status":"ok","version":"%s"}\n' "$STUB_VERSION"
    ;;
  *)
    file="$STUB_DOWNLOADS/${url##*/}"
    [[ -f "$file" ]] || exit 22
    cp "$file" "$output"
    ;;
esac
exit 0
"""

TOFU_STUB = r"""#!/usr/bin/env bash
directory=""
for argument in "$@"; do
  case "$argument" in -chdir=*) directory="${argument#-chdir=}" ;; esac
done
state="absent"
[[ -n "$directory" && -f "$directory/terraform.tfstate" ]] && state="present"
printf 'tofu %s state=%s\n' "$*" "$state" >> "$STUB_LOG"
case " $* " in
  *" plan "*)
    for argument in "$@"; do
      case "$argument" in -out=*) printf 'saved plan\n' > "${argument#-out=}" ;; esac
    done
    if [[ -n "${STUB_BUILD_PACKAGE:-}" ]]; then
      mkdir -p "$directory/.terraform/build"
      printf 'lambda package\n' > "$directory/.terraform/build/$STUB_BUILD_PACKAGE"
    fi
    ;;
  *" apply "*)
    [[ -z "${FAIL_APPLY:-}" ]] || exit 1
    [[ -n "${STUB_CREATE_BUCKET:-}" ]] && mkdir -p "$STUB_S3/$STUB_CREATE_BUCKET"
    if [[ "$directory" == */bootstrap ]]; then
      printf '{"serial": %s}\n' "${STUB_STATE_SERIAL:-1}" > "$directory/terraform.tfstate"
    fi
    ;;
  *" output"*) echo 'state_bucket_name = "motionile-tofu-state-123456789012"' ;;
esac
exit 0
"""

TOOL_STUB = r"""#!/usr/bin/env bash
credentials="${AWS_ACCESS_KEY_ID:-}${AWS_SECRET_ACCESS_KEY:-}${AWS_SESSION_TOKEN:-}"
credentials="$credentials${AWS_CONTAINER_CREDENTIALS_RELATIVE_URI:-}${AWS_CONTAINER_CREDENTIALS_FULL_URI:-}"
tool="$(basename "$0")"
printf '%s %s WEB_BASE_URL=%s CI=%s AWS=%s\n' "$tool" "$*" "${WEB_BASE_URL:-}" "${CI:-}" "$credentials" >> "$STUB_LOG"
[[ "$(basename "$0")" == "pnpm" && "$*" == *"run smoke"* && -n "${FAIL_SMOKE:-}" ]] && exit 1
[[ "$(basename "$0")" == "trivy" && "$*" == *"--exit-code 1"* && -n "${FAIL_SCAN:-}" ]] && exit 1
if [[ "$(basename "$0")" == "trivy" && "$*" == *"--format cyclonedx"* ]]; then
  previous=""
  for argument in "$@"; do
    [[ "$previous" == "--output" ]] && printf '{"bomFormat":"CycloneDX","components":[{}]}' > "$argument"
    previous="$argument"
  done
fi
[[ "$1" == "--version" ]] && echo 0.0.0
exit 0
"""

INSTALLER_STUB = r"""#!/usr/bin/env bash
printf 'install-build-tools %s\n' "$*" >> "$STUB_LOG"
directory="$1"
shift
mkdir -p "$directory/bin"
for tool in "$@"; do
  cp "$STUB_DIR/tool" "$directory/bin/$tool"
done
"""


@dataclass
class Sandbox:
    root: Path
    stub_dir: Path
    env: dict[str, str] = field(default_factory=dict[str, str])

    @property
    def store(self) -> Path:
        return self.stub_dir / "store"

    @property
    def s3(self) -> Path:
        return self.stub_dir / "s3"

    @property
    def log(self) -> list[str]:
        path = self.stub_dir / "calls.log"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def stored_path(self, name: str) -> Path:
        return self.store / name.replace("/", "%")

    def put(self, name: str, value: str, parameter_type: str = "SecureString", key: str = "alias/aws/ssm") -> None:
        path = self.stored_path(name)
        path.with_suffix(".value").write_text(value, encoding="utf-8")
        path.with_suffix(".type").write_text(parameter_type, encoding="utf-8")
        path.with_suffix(".key").write_text(key if parameter_type == "SecureString" else "", encoding="utf-8")

    def value(self, name: str) -> str | None:
        path = self.stored_path(name).with_suffix(".value")
        return path.read_text(encoding="utf-8") if path.exists() else None

    def key_of(self, name: str) -> str:
        return self.stored_path(name).with_suffix(".key").read_text(encoding="utf-8")

    def type_of(self, name: str) -> str:
        return self.stored_path(name).with_suffix(".type").read_text(encoding="utf-8")

    def run(
        self, script: Path, *arguments: str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603
            [str(script), *arguments],
            env={**self.env, **(extra_env or {})},
            capture_output=True,
            text=True,
            check=False,
        )


def write_stub(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def make_sandbox(tmp_path: Path) -> Sandbox:
    root = tmp_path / "repository"
    shutil.copytree(DEPLOY_DIR, root / "deploy")
    shutil.copytree(INFRA_SCRIPTS, root / "infra" / "scripts")
    (root / "infra" / "aws" / "bootstrap").mkdir(parents=True)
    (root / "infra" / "aws" / "envs" / "production").mkdir(parents=True)
    shutil.copy2(REPOSITORY_ROOT / ".node-version", root / ".node-version")
    shutil.copy2(REPOSITORY_ROOT / "package.json", root / "package.json")
    stub_dir = tmp_path / "stubs"
    bin_dir = stub_dir / "bin"
    bin_dir.mkdir(parents=True)
    for name, content in (
        ("aws", AWS_STUB),
        ("docker", DOCKER_STUB),
        ("git", GIT_STUB),
        ("ssh", SSH_STUB),
        ("rsync", RSYNC_STUB),
        ("curl", CURL_STUB),
        ("tofu", TOFU_STUB),
    ):
        write_stub(bin_dir / name, content)
    write_stub(stub_dir / "tool", TOOL_STUB)
    for directory in ("store", "s3", "downloads"):
        (stub_dir / directory).mkdir()
    console = stub_dir / "console.txt"
    console.write_text(
        "boot noise\r\n-----BEGIN SSH HOST KEY KEYS-----\r\n"
        "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTY root@ip\r\n"
        f"{HOST_KEY} root@ip\r\n-----END SSH HOST KEY KEYS-----\r\n",
        encoding="utf-8",
    )
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
        "STUB_LOG": str(stub_dir / "calls.log"),
        "STUB_DIR": str(stub_dir),
        "STUB_STORE": str(stub_dir / "store"),
        "STUB_S3": str(stub_dir / "s3"),
        "STUB_DOWNLOADS": str(stub_dir / "downloads"),
        "STUB_CONSOLE": str(console),
        "STUB_BUILD_IP": BUILD_IP,
        "STUB_VERSION": RELEASE,
        "STUB_HEAD": COMMIT,
        "AWS_REGION": "ap-south-1",
    }
    return Sandbox(root=root, stub_dir=stub_dir, env=env)


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    return make_sandbox(tmp_path)


def release_env(sandbox: Sandbox, environment: str = "staging") -> dict[str, str]:
    return {
        "TARGET_ENVIRONMENT": environment,
        "ECR_REGISTRY": REGISTRY,
        "SECURITY_GROUP_ID": "sg-0123456789abcdef0",
        "INSTANCE_ID": "i-0123456789abcdef0",
        "DEPLOY_HOST": DEPLOY_HOST,
        "API_URL": "https://api.example.com",
        "MCP_URL": "https://mcp.example.com",
        "WEB_URL": "https://example.com",
        "ARTIFACT_BUCKET": f"motionile-{environment}-123456789012-release-artifacts",
        "SOURCE_BRANCH": "prod",
        "CI_PROJECT_NAME": CI_PROJECT,
        "SOURCE_COMMIT": COMMIT,
        "CODEBUILD_RESOLVED_SOURCE_VERSION": COMMIT,
        "CODEBUILD_BUILD_ID": f"motionile-{environment}-release:4b0c5f7e-0000-4000-8000-000000000042",
        "RELEASE_WORK_DIR": str(sandbox.stub_dir / "work"),
        "RELEASE_SSH_ATTEMPTS": "2",
        "RELEASE_SSH_DELAY_SECONDS": "0",
        "STUB_IMAGES_EXIST": "1",
        "AWS_ACCESS_KEY_ID": "stub-access-key",
        "AWS_SECRET_ACCESS_KEY": "stub-secret-key",
        "AWS_SESSION_TOKEN": "stub-session-token",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI": "/v2/credentials/stub",
    }


def digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def trust_record_of(environment: str = "staging") -> str:
    return json.dumps(
        {
            "motionile-api": digest(f"{environment}/motionile-api"),
            "motionile-worker": digest(f"{environment}/motionile-worker"),
        }
    )


CI_BUILDSPEC = "version: 0.2\nphases:\n  build:\n    commands:\n      - bash deploy/scripts/codebuild-ci.sh\n"
CI_LOCATION = "https://github.com/The-GenAI-Labs/motionile.git"
WEBHOOK = "GitHub-Hookshot/7f3a9c1"


CI_ENVIRONMENT: dict[str, Any] = {
    "image": "aws/codebuild/standard:7.0",
    "computeType": "BUILD_GENERAL1_LARGE",
    "privilegedMode": False,
    "environmentVariables": [],
}
CI_ROLE = "arn:aws:iam::123456789012:role/motionile-ci-codebuild"


def record_ci_builds(
    sandbox: Sandbox,
    builds: Iterable[tuple[str, str] | tuple[str, str, str, str]],
    location: str = CI_LOCATION,
    environment: dict[str, Any] | None = None,
    service_role: str = CI_ROLE,
) -> None:
    documents = [
        {
            "id": f"{CI_PROJECT}:{index}",
            "resolvedSourceVersion": build[0],
            "buildStatus": build[1],
            "initiator": build[2] if len(build) > 2 else WEBHOOK,
            "source": {"location": location, "buildspec": build[3] if len(build) > 3 else CI_BUILDSPEC},
            "environment": {**CI_ENVIRONMENT, **(environment or {})},
            "serviceRole": service_role,
        }
        for index, build in enumerate(builds)
    ]
    (sandbox.stub_dir / "ci-builds.json").write_text(json.dumps(documents), encoding="utf-8")
    project = {
        "projects": [
            {
                "name": CI_PROJECT,
                "source": {"location": CI_LOCATION, "buildspec": CI_BUILDSPEC},
                "environment": CI_ENVIRONMENT,
                "serviceRole": CI_ROLE,
            }
        ]
    }
    (sandbox.stub_dir / "ci-project.json").write_text(json.dumps(project), encoding="utf-8")


def seed_release_parameters(
    sandbox: Sandbox, environment: str = "staging", known_hosts: bool = True, trust_record: bool = True
) -> None:
    deploy_key = f"alias/motionile-{environment}-deploy-parameters"
    sandbox.put(f"/motionile-deploy/{environment}/DATABASE_MIGRATION_URL", MIGRATION_URL, key=deploy_key)
    sandbox.put(f"/motionile-deploy/{environment}/DEPLOY_SSH_PRIVATE_KEY", PRIVATE_KEY, key=deploy_key)
    sandbox.put(f"/motionile-deploy/{environment}/HF_TOKEN", HUGGING_FACE_VALUE, key=deploy_key)
    if known_hosts:
        sandbox.put(
            f"/motionile-deploy/{environment}/DEPLOY_SSH_KNOWN_HOSTS", f"{DEPLOY_HOST} {HOST_KEY}", key=deploy_key
        )
    if trust_record:
        sandbox.put(
            f"/motionile-deploy/{environment}/images/{COMMIT}", trust_record_of(environment), parameter_type="String"
        )
    record_ci_builds(sandbox, [(OTHER_COMMIT, "SUCCEEDED"), (COMMIT, "FAILED"), (COMMIT, "SUCCEEDED")])


def stub_installer(sandbox: Sandbox) -> None:
    write_stub(sandbox.root / "deploy" / "scripts" / "install-build-tools.sh", INSTALLER_STUB)


def run_release(sandbox: Sandbox, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    stub_installer(sandbox)
    script = sandbox.root / "deploy" / "scripts" / "codebuild-release.sh"
    return sandbox.run(script, extra_env={**release_env(sandbox), **(extra_env or {})})


def ingress_calls(sandbox: Sandbox, operation: str) -> list[str]:
    return [call for call in sandbox.log if call.startswith(f"ec2 {operation}-security-group-ingress")]


def first_index(sandbox: Sandbox, predicate: Callable[[str], bool]) -> int:
    return next(index for index, call in enumerate(sandbox.log) if predicate(call))


def test_the_release_pipes_the_tag_the_release_and_the_owner_url_to_deploy_sh_on_stdin(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox)

    ssh_calls = [call for call in sandbox.log if call.startswith("ssh ") and not call.endswith(" true")]
    assert result.returncode == 0, result.stdout + result.stderr
    assert (sandbox.stub_dir / "ssh-stdin").read_text(encoding="utf-8") == f"{COMMIT} {RELEASE}\n{MIGRATION_URL}\n"
    assert len(ssh_calls) == 1
    assert ssh_calls[0].endswith(
        'motionile-target read -r tag release && /srv/motionile/bundle/scripts/deploy.sh "$tag" "$release"'
    )
    assert "owner-secret" not in result.stdout + result.stderr
    assert all("owner-secret" not in call and "private-key-material" not in call for call in sandbox.log)
    assert "private-key-material" not in result.stdout + result.stderr
    assert f"released {COMMIT} to staging as {RELEASE}" in result.stdout


def run_smoke(sandbox: Sandbox, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    stub_installer(sandbox)
    env = {
        "WEB_URL": "https://example.com",
        "SMOKE_TOOLS_DIR": str(sandbox.stub_dir / "smoke-tools"),
        "AWS_ACCESS_KEY_ID": "stub-access-key",
        "AWS_SECRET_ACCESS_KEY": "stub-secret-key",
        "AWS_SESSION_TOKEN": "stub-session-token",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI": "/v2/credentials/stub",
        **(extra_env or {}),
    }
    return sandbox.run(sandbox.root / "deploy" / "scripts" / "codebuild-smoke.sh", extra_env=env)


def test_the_smoke_test_runs_in_its_own_project_without_aws_credentials(sandbox: Sandbox) -> None:
    result = run_smoke(sandbox)

    pnpm_calls = [call for call in sandbox.log if call.startswith("pnpm ")]
    smoke = [call for call in pnpm_calls if " run smoke " in call]
    assert result.returncode == 0, result.stdout + result.stderr
    assert smoke == ["pnpm --filter @motionile/tests run smoke WEB_BASE_URL=https://example.com CI=true AWS="]
    assert "pnpm install --frozen-lockfile --filter @motionile/tests... WEB_BASE_URL= CI=true AWS=" in pnpm_calls
    assert all(call.endswith(" AWS=") for call in pnpm_calls)
    assert f"install-build-tools {sandbox.stub_dir}/smoke-tools node pnpm" in sandbox.log
    smoke_script = SMOKE_SCRIPT.read_text(encoding="utf-8")
    assert "readonly AWS_CREDENTIAL_VARIABLES=(" + " ".join(CREDENTIAL_VARIABLES) + ")" in smoke_script
    assert 'env "${unset_arguments[@]}" "$@"' in smoke_script


def test_the_smoke_test_refuses_a_web_url_that_is_not_https(sandbox: Sandbox) -> None:
    result = run_smoke(sandbox, {"WEB_URL": "http://example.com"})

    assert result.returncode != 0
    assert not any(call.startswith("pnpm ") for call in sandbox.log)


def test_the_release_no_longer_runs_the_smoke_test_next_to_its_credentials(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox)

    assert result.returncode == 0, result.stdout + result.stderr
    assert not any(call.startswith(("pnpm ", "node ")) for call in sandbox.log)
    assert "run smoke" not in RELEASE_SCRIPT.read_text(encoding="utf-8")


def test_a_failed_version_check_fails_the_release(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {"STUB_VERSION": "sha-ffffffffffff"})

    assert result.returncode != 0
    assert f"reports release sha-ffffffffffff instead of {RELEASE}" in result.stderr
    assert not any("run smoke" in call for call in sandbox.log)


def test_the_release_opens_port_22_only_for_its_own_ip_and_revokes_it_after_the_deploy(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    run_release(sandbox)

    authorized = ingress_calls(sandbox, "authorize")
    revoked = ingress_calls(sandbox, "revoke")
    assert len(authorized) == 1
    permissions = json.loads(authorized[0].split("--ip-permissions ", 1)[1])
    assert permissions[0]["IpProtocol"] == "tcp"
    assert permissions[0]["FromPort"] == permissions[0]["ToPort"] == 22
    assert permissions[0]["IpRanges"][0]["CidrIp"] == f"{BUILD_IP}/32"
    assert re.fullmatch(
        r"codebuild-[0-9]{10}-motionile-staging-release:4b0c5f7e-0000-4000-8000-000000000042",
        permissions[0]["IpRanges"][0]["Description"],
    )
    assert len(revoked) == 1
    assert f'"CidrIp":"{BUILD_IP}/32"' in revoked[0]
    deploy_index = first_index(sandbox, lambda call: "deploy.sh" in call)
    revoke_index = sandbox.log.index(revoked[0])
    health_index = first_index(sandbox, lambda call: "/health/" in call)
    assert deploy_index < revoke_index < health_index
    assert not (sandbox.stub_dir / "work" / "ssh").exists()


@pytest.mark.parametrize("failure", ["FAIL_SSH", "FAIL_RSYNC", "FAIL_DEPLOY", "FAIL_AUTHORIZE", "FAIL_HEALTH"])
def test_the_release_always_revokes_port_22_and_deletes_the_key(sandbox: Sandbox, failure: str) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {failure: "1"})

    assert result.returncode != 0
    assert len(ingress_calls(sandbox, "revoke")) == 1
    assert f'"CidrIp":"{BUILD_IP}/32"' in ingress_calls(sandbox, "revoke")[0]
    assert not (sandbox.stub_dir / "work" / "ssh").exists()
    assert not (sandbox.stub_dir / "work" / "build-ip").exists()


def test_the_cleanup_step_revokes_port_22_left_by_a_killed_release(sandbox: Sandbox) -> None:
    work = sandbox.stub_dir / "work"
    (work / "ssh").mkdir(parents=True)
    (work / "ssh" / "deploy_key").write_text(PRIVATE_KEY, encoding="utf-8")
    (work / "build-ip").write_text(f"{BUILD_IP}\n", encoding="utf-8")
    script = sandbox.root / "deploy" / "scripts" / "codebuild-release.sh"

    result = sandbox.run(script, "cleanup", extra_env=release_env(sandbox))

    assert result.returncode == 0, result.stderr
    assert len(ingress_calls(sandbox, "revoke")) == 1
    assert not (work / "ssh").exists()
    assert not (work / "build-ip").exists()


def test_every_release_first_sweeps_codebuild_port_22_rules_left_behind(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)
    rules = {
        "SecurityGroupRules": [
            ssh_rule("sgr-1", "192.0.2.5/32", "codebuild-1700000000-motionile-staging-release:old"),
            ssh_rule("sgr-2", "192.0.2.6/32", "codebuild-41"),
            ssh_rule("sgr-3", "192.0.2.7/32", "github-run-99"),
            {**ssh_rule("sgr-4", "0.0.0.0/0", "codebuild-not-ssh"), "FromPort": 443, "ToPort": 443},
            {**ssh_rule("sgr-5", "0.0.0.0/0", "codebuild-udp"), "IpProtocol": "udp"},
            {**ssh_rule("sgr-6", "0.0.0.0/0", "codebuild-range"), "FromPort": 20},
            ssh_rule("sgr-7", "0.0.0.0/0", "codebuild-egress", egress=True),
        ]
    }
    (sandbox.stub_dir / "rules.json").write_text(json.dumps(rules), encoding="utf-8")

    result = run_release(sandbox)

    revoked = ingress_calls(sandbox, "revoke")
    assert result.returncode == 0, result.stdout + result.stderr
    swept = [call for call in revoked if "192.0.2." in call]
    assert len(swept) == 2
    assert '"CidrIp":"192.0.2.5/32"' in swept[0]
    assert '"CidrIp":"192.0.2.6/32"' in swept[1]
    assert all('"IpProtocol":"tcp","FromPort":22,"ToPort":22' in call for call in revoked)
    assert not any("0.0.0.0/0" in call for call in revoked)
    sweep_index = first_index(sandbox, lambda call: '"CidrIp":"192.0.2.6/32"' in call)
    assert sweep_index < first_index(sandbox, lambda call: call.startswith("ec2 authorize-security-group-ingress"))
    assert "revoked the stale port 22 rule codebuild-41 for 192.0.2.6/32" in result.stdout


def test_the_release_refuses_a_commit_that_is_not_on_the_source_branch(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {"STUB_NOT_ANCESTOR": "1", "STUB_IMAGES_EXIST": ""})

    assert result.returncode != 0
    assert f"{COMMIT} is not on origin/prod" in result.stderr
    assert any(
        call.startswith("git -C") and "fetch --quiet --no-tags origin +refs/heads/prod:refs/remotes/origin/prod" in call
        for call in sandbox.log
    )
    assert not any(call.startswith(("build ", "push ")) for call in sandbox.log)
    assert ingress_calls(sandbox, "authorize") == []


def test_the_release_unshallows_the_clone_before_the_ancestry_check(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {"STUB_SHALLOW": "true"})

    assert result.returncode == 0, result.stdout + result.stderr
    unshallow = first_index(sandbox, lambda call: "--unshallow" in call)
    assert unshallow < first_index(sandbox, lambda call: "merge-base --is-ancestor" in call)


def test_the_release_refuses_a_checkout_other_than_the_resolved_commit(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {"STUB_HEAD": OTHER_COMMIT})

    assert result.returncode != 0
    assert f"the checkout is {OTHER_COMMIT} but CodeBuild resolved {COMMIT}" in result.stderr


def test_the_release_refuses_a_commit_other_than_the_approved_one(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {"SOURCE_COMMIT": OTHER_COMMIT, "STUB_IMAGES_EXIST": ""})

    assert result.returncode != 0
    assert f"the checkout is {COMMIT} but the pipeline approved {OTHER_COMMIT}" in result.stderr
    assert not any(call.startswith(("build ", "push ", "ssm put-parameter")) for call in sandbox.log)


@pytest.mark.parametrize("missing", ["SOURCE_COMMIT", "CODEBUILD_RESOLVED_SOURCE_VERSION"])
def test_the_release_needs_the_approved_and_the_resolved_commit(sandbox: Sandbox, missing: str) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {missing: ""})

    assert result.returncode != 0
    assert f"{missing} is not set" in result.stderr


@pytest.mark.parametrize(
    "builds",
    [
        [],
        [(COMMIT, "FAILED"), (COMMIT, "IN_PROGRESS")],
        [(OTHER_COMMIT, "SUCCEEDED")],
        [(COMMIT, "SUCCEEDED", "someone@example.com", "version: 0.2\nphases: {}\n")],
    ],
    ids=["no-build", "no-success", "other-commit", "overridden-buildspec"],
)
def test_the_release_refuses_a_commit_without_a_succeeded_ci_build(
    sandbox: Sandbox, builds: list[tuple[str, str] | tuple[str, str, str, str]]
) -> None:
    seed_release_parameters(sandbox)
    record_ci_builds(sandbox, builds)

    result = run_release(sandbox, {"STUB_IMAGES_EXIST": ""})

    assert result.returncode != 0
    assert f"{CI_PROJECT} has no SUCCEEDED build of {COMMIT}" in result.stderr
    assert any(
        f"codebuild list-builds-for-project --region ap-south-1 --project-name {CI_PROJECT}" in call
        for call in sandbox.log
    )
    assert not any(call.startswith(("build ", "push ")) for call in sandbox.log)
    assert ingress_calls(sandbox, "authorize") == []


def test_the_release_accepts_a_manual_ci_build_that_ran_the_project_buildspec(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)
    record_ci_builds(sandbox, [(COMMIT, "SUCCEEDED", "administrator", CI_BUILDSPEC)])

    result = run_release(sandbox)

    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{CI_PROJECT} succeeded for {COMMIT}" in result.stdout
    assert f"codebuild batch-get-projects --region ap-south-1 --names {CI_PROJECT} --output json" in sandbox.log


@pytest.mark.parametrize(
    ("environment", "service_role"),
    [
        ({"image": "attacker/image:latest"}, CI_ROLE),
        ({"computeType": "BUILD_GENERAL1_SMALL"}, CI_ROLE),
        ({"privilegedMode": True}, CI_ROLE),
        ({"environmentVariables": [{"name": "SKIP", "value": "1", "type": "PLAINTEXT"}]}, CI_ROLE),
        ({}, "arn:aws:iam::123456789012:role/another"),
    ],
    ids=["image", "compute-type", "privileged-mode", "variables", "service-role"],
)
def test_the_release_refuses_a_manual_ci_build_with_overridden_settings(
    sandbox: Sandbox, environment: dict[str, Any], service_role: str
) -> None:
    seed_release_parameters(sandbox)
    record_ci_builds(
        sandbox,
        [(COMMIT, "SUCCEEDED", "administrator", CI_BUILDSPEC)],
        environment=environment,
        service_role=service_role,
    )

    result = run_release(sandbox)

    assert result.returncode != 0
    assert "has no SUCCEEDED build" in result.stderr


def test_the_release_accepts_a_webhook_ci_build_whatever_its_settings(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)
    record_ci_builds(sandbox, [(COMMIT, "SUCCEEDED")], environment={"computeType": "BUILD_GENERAL1_XLARGE"})

    result = run_release(sandbox)

    assert result.returncode == 0, result.stdout + result.stderr


def test_the_release_refuses_a_ci_build_of_another_repository(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)
    record_ci_builds(sandbox, [(COMMIT, "SUCCEEDED")], location="https://github.com/someone/fork.git")

    result = run_release(sandbox)

    assert result.returncode != 0
    assert "has no SUCCEEDED build" in result.stderr


def test_the_release_builds_missing_images_with_the_host_engine_and_hf_token_only_as_a_buildkit_secret(
    sandbox: Sandbox,
) -> None:
    seed_release_parameters(sandbox, trust_record=False)

    result = run_release(sandbox, {"STUB_IMAGES_EXIST": ""})

    builds = [call for call in sandbox.log if call.startswith("build ")]
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(builds) == 2
    api, worker = builds
    assert "--target api" in api
    assert "--build-arg PROMPTGUARD_SOURCE=export" in api
    assert "--secret id=HF_TOKEN,src=" in api
    assert "--target worker" in worker
    assert "--build-arg PROMPTGUARD_SOURCE=empty" in worker
    assert "--secret" not in worker
    for build in builds:
        assert "HF_TOKEN=" not in build.replace("id=HF_TOKEN,src=", "")
        assert "--cache-from" not in build
        assert "--cache-to" not in build
        assert "--builder" not in build
    assert not any(call.startswith("buildx") for call in sandbox.log)
    assert (sandbox.stub_dir / "secret-seen").read_text(encoding="utf-8") == HUGGING_FACE_VALUE
    assert HUGGING_FACE_VALUE not in result.stdout + result.stderr
    assert all(HUGGING_FACE_VALUE not in call for call in sandbox.log)
    assert not (sandbox.stub_dir / "work" / "hf-token").exists()


def test_the_release_scans_both_saved_images_before_pushing_and_records_their_digests(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, trust_record=False)

    result = run_release(sandbox, {"STUB_IMAGES_EXIST": ""})

    work = sandbox.stub_dir / "work"
    assert result.returncode == 0, result.stdout + result.stderr
    for image in ("motionile-api", "motionile-worker"):
        reference = f"{REGISTRY}/staging/{image}:{COMMIT}"
        save = sandbox.log.index(f"save --output {work}/images/{image}.tar {reference}")
        scan = first_index(
            sandbox,
            lambda call, image=image: (
                call.startswith("trivy image") and f"--input {work}/images/{image}.tar {SCAN_FLAGS}" in call
            ),
        )
        push = sandbox.log.index(f"push --quiet {reference}")
        assert save < scan < push
    last_scan = max(index for index, call in enumerate(sandbox.log) if call.startswith("trivy image"))
    first_push = first_index(sandbox, lambda call: call.startswith("push "))
    assert last_scan < first_push
    assert not any("docker.sock" in call for call in sandbox.log)
    assert json.loads(sandbox.value(TRUST_RECORD) or "null") == json.loads(trust_record_of())
    assert not (sandbox.value(TRUST_RECORD) or "").endswith("\n")
    assert sandbox.type_of(TRUST_RECORD) == "String"
    record_put = next(call for call in sandbox.log if call.startswith("ssm put-parameter") and TRUST_RECORD in call)
    assert "--no-overwrite" in record_put
    assert "--overwrite" not in record_put.replace("--no-overwrite", "")


def test_a_failed_scan_pushes_nothing_and_records_nothing(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, trust_record=False)

    result = run_release(sandbox, {"STUB_IMAGES_EXIST": "", "FAIL_SCAN": "1"})

    assert result.returncode != 0
    assert not any(call.startswith("push ") for call in sandbox.log)
    assert sandbox.value(TRUST_RECORD) is None
    assert ingress_calls(sandbox, "authorize") == []


def test_existing_tags_deploy_only_with_a_matching_trust_record(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox)

    assert result.returncode == 0, result.stdout + result.stderr
    assert not any(call.startswith(("build ", "push ")) for call in sandbox.log)
    assert f"both images of {COMMIT} match the trust record {TRUST_RECORD}" in result.stdout


def test_existing_tags_without_a_trust_record_are_never_deployed(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, trust_record=False)

    result = run_release(sandbox)

    assert result.returncode != 0
    assert "exist without the trust record" in result.stderr
    assert not any(call.startswith(("build ", "push ")) for call in sandbox.log)
    assert ingress_calls(sandbox, "authorize") == []
    assert not (sandbox.stub_dir / "ssh-stdin").exists()


def test_an_existing_tag_with_another_digest_is_never_deployed(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)
    (sandbox.stub_dir / "digest-staging_motionile-worker").write_text(
        digest("pushed by someone else"), encoding="utf-8"
    )

    result = run_release(sandbox)

    assert result.returncode != 0
    assert "but the trust record names" in result.stderr
    assert ingress_calls(sandbox, "authorize") == []


def test_a_single_existing_tag_stops_the_release(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, trust_record=False)
    (sandbox.stub_dir / "pushed-staging_motionile-api").touch()

    result = run_release(sandbox, {"STUB_IMAGES_EXIST": ""})

    assert result.returncode != 0
    assert f"only staging/motionile-api:{COMMIT} exists" in result.stderr
    assert not any(call.startswith(("build ", "push ")) for call in sandbox.log)


def test_a_trust_record_without_its_images_stops_the_release_before_building(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {"STUB_IMAGES_EXIST": ""})

    assert result.returncode != 0
    assert "exists but the images of" in result.stderr
    assert not any(call.startswith(("build ", "push ")) for call in sandbox.log)


def test_the_first_release_pins_the_host_key_from_the_console_output_once(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, known_hosts=False)

    result = run_release(sandbox)

    name = "/motionile-deploy/staging/DEPLOY_SSH_KNOWN_HOSTS"
    assert result.returncode == 0, result.stdout + result.stderr
    assert sandbox.value(name) == f"{DEPLOY_HOST} {HOST_KEY}"
    assert sandbox.type_of(name) == "SecureString"
    assert sandbox.key_of(name) == "alias/motionile-staging-deploy-parameters"
    assert any(call.startswith("ec2 get-console-output") and "--latest" in call for call in sandbox.log)
    pin = next(call for call in sandbox.log if call.startswith("ssm put-parameter") and name in call)
    assert "--no-overwrite" in pin
    assert (sandbox.stub_dir / "ssh-stdin").exists()


def test_the_release_stops_without_a_host_key_to_pin(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, known_hosts=False)
    Path(sandbox.env["STUB_CONSOLE"]).write_text("cloud-init still running\n", encoding="utf-8")

    result = run_release(sandbox)

    assert result.returncode != 0
    assert "lists no ssh-ed25519 host key yet" in result.stderr
    assert sandbox.value("/motionile-deploy/staging/DEPLOY_SSH_KNOWN_HOSTS") is None
    assert not (sandbox.stub_dir / "ssh-stdin").exists()
    assert len(ingress_calls(sandbox, "revoke")) == 1


def test_the_release_refuses_a_pinned_key_for_another_host(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)
    sandbox.put("/motionile-deploy/staging/DEPLOY_SSH_KNOWN_HOSTS", f"192.0.2.1 {HOST_KEY}")

    result = run_release(sandbox)

    assert result.returncode != 0
    assert "an administrator deletes it so the next release pins the key again" in result.stderr
    assert not (sandbox.stub_dir / "ssh-stdin").exists()


def test_a_production_release_uploads_both_sboms_from_saved_images(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, environment="production")
    bucket = "motionile-production-123456789012-release-artifacts"
    (sandbox.s3 / bucket).mkdir()

    result = run_release(sandbox, release_env(sandbox, "production"))

    work = sandbox.stub_dir / "work"
    assert result.returncode == 0, result.stdout + result.stderr
    for image in ("motionile-api", "motionile-worker"):
        assert (sandbox.s3 / bucket / "sbom" / RELEASE / f"{image}-{RELEASE}.cdx.json").exists()
        pinned = f"{REGISTRY}/production/{image}@{digest(f'production/{image}')}"
        assert f"pull --quiet {pinned}" in sandbox.log
        assert any(
            call.startswith("trivy image") and f"--input {work}/images/{image}.tar --format cyclonedx" in call
            for call in sandbox.log
        )


def workflow_step(workflow: str, name: str) -> str:
    document = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    for job in document["jobs"].values():
        for step in job.get("steps", []):
            if step.get("name") == name:
                return str(step["run"])
    raise AssertionError(name)


def install_pin(name: str) -> str:
    match = re.search(rf'^readonly {name}="([^"]+)"$', INSTALL_BUILD_TOOLS.read_text(encoding="utf-8"), re.MULTILINE)
    assert match is not None, name
    return match.group(1)


def test_the_parity_check_and_the_trivy_scan_match_deploy_staging() -> None:
    release = RELEASE_SCRIPT.read_text(encoding="utf-8")
    parity = workflow_step("deploy-staging.yml", "Check the prompt-injection model passed its parity gate")
    scan = workflow_step("deploy-staging.yml", "Scan with Trivy")

    snippet = re.search(r"-c '(.+)'$", parity.strip())
    assert snippet is not None
    assert f"readonly PROMPT_GUARD_PARITY_CHECK='{snippet.group(1)}'" in release
    assert 'docker run --rm --entrypoint python "$1" -c "$PROMPT_GUARD_PARITY_CHECK"' in release
    trivy_image = re.search(r"aquasec/trivy:([0-9.]+)", scan)
    assert trivy_image is not None
    assert install_pin("TRIVY_VERSION") == trivy_image.group(1)
    flags = scan.split('"$IMAGE_REFERENCE"')[1].split()
    assert flags == ["--scanners", "vuln", "--severity", "HIGH,CRITICAL", "--ignore-unfixed", "--exit-code", "1"]
    assert (
        'readonly TRIVY_SCAN_ARGUMENTS=(--scanners vuln --severity "HIGH,CRITICAL" --ignore-unfixed --exit-code 1)'
        in release
    )


def test_the_release_deploys_exactly_as_the_deploy_workflow_does() -> None:
    release = RELEASE_SCRIPT.read_text(encoding="utf-8")
    deploy = workflow_step("_deploy.yml", "Run deploy.sh with the owner database URL on stdin")
    upload = workflow_step("_deploy.yml", "Upload the deploy bundle")

    assert 'printf \'%s %s\\n%s\\n\' "$IMAGE_TAG" "$RELEASE_VERSION" "$migration_url"' in deploy
    assert 'printf \'%s %s\\n%s\\n\' "$image_tag" "$release_version" "$migration_url"' in release
    remote = '\'read -r tag release && /srv/motionile/bundle/scripts/deploy.sh "$tag" "$release"\''
    assert remote in deploy
    assert remote in release
    assert "--chmod=Du=rwx,Dg=rx,Do=,Fu=rw,Fg=r,Fo= --executability" in upload
    assert "--chmod=Du=rwx,Dg=rx,Do=,Fu=rw,Fg=r,Fo= --executability" in release


@pytest.mark.parametrize("path", [*CODEBUILD_SCRIPTS, *BUILDSPECS], ids=lambda path: path.name)
def test_codebuild_files_never_skip_verification_or_trace_secrets(path: Path) -> None:
    content = path.read_text(encoding="utf-8")

    assert "--no-verify" not in content
    assert not re.search(r"StrictHostKeyChecking\s*=?\s*no", content, re.IGNORECASE)
    assert not re.search(r"^\s*set\s+-[a-z]*x", content, re.MULTILINE)
    assert "set -o xtrace" not in content
    assert "insecure" not in content.lower()
    assert "--build-arg HF_TOKEN" not in content
    assert "docker.sock" not in content
    assert "--cache-from" not in content
    assert "--cache-to" not in content
    assert "moby/buildkit" not in content
    assert "aquasec/trivy" not in content


def test_the_release_checks_the_host_key_strictly() -> None:
    release = RELEASE_SCRIPT.read_text(encoding="utf-8")

    assert "StrictHostKeyChecking yes" in release
    assert "GlobalKnownHostsFile /dev/null" in release
    assert "trap on_exit EXIT" in release


def render(path: Path) -> str:
    content = path.read_text(encoding="utf-8")
    if not path.name.endswith(".tftpl"):
        return content
    assert "%{" not in content
    rendered = re.sub(r"\$\{([a-z_]+)\}", lambda match: TEMPLATE_VALUES[match.group(1)], content)
    assert "${" not in rendered, path.name
    return rendered


def load_buildspec(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], yaml.safe_load(render(path)))


def buildspec_commands(path: Path) -> list[str]:
    buildspec = load_buildspec(path)
    return [
        command
        for phase in buildspec["phases"].values()
        for block in ("commands", "finally")
        for command in phase.get(block, [])
    ]


def is_guard(command: str) -> bool:
    return command in ANCESTRY_COMMANDS or command.startswith(("test ", "export PLAN_SHA256="))


@pytest.mark.parametrize("path", BUILDSPECS, ids=lambda path: path.name)
def test_the_buildspecs_only_call_checked_scripts(path: Path) -> None:
    buildspec = load_buildspec(path)

    assert buildspec["version"] == 0.2
    assert buildspec["env"]["shell"] == "bash"
    assert "secrets-manager" not in buildspec["env"]
    assert "parameter-store" not in buildspec["env"]
    assert all(phase.get("on-failure") == "ABORT" for phase in buildspec["phases"].values())
    commands = buildspec_commands(path)
    assert commands
    for command in commands:
        if is_guard(command):
            continue
        match = re.fullmatch(r"bash ((?:deploy|infra)/scripts/[a-z-]+\.sh)( [a-z/]+)?", command)
        assert match is not None, command
        script = REPOSITORY_ROOT / match.group(1)
        assert script.is_file(), command
        assert script.stat().st_mode & stat.S_IXUSR, command


@pytest.mark.parametrize("path", GATED_BUILDSPECS, ids=lambda path: path.name)
def test_the_gated_buildspecs_refuse_other_initiators_and_commits_before_running_anything(path: Path) -> None:
    commands = buildspec_commands(path)
    first_script = next(index for index, command in enumerate(commands) if command.startswith("bash "))
    guards = commands[:first_script]

    assert guards[0].startswith(INITIATOR_CHECK + " || ")
    assert guards[1].startswith(COMMIT_CHECK + " || ")
    if path.name != "smoke.yml.tftpl":
        assert tuple(guard for guard in guards if guard in ANCESTRY_COMMANDS) == ANCESTRY_COMMANDS
    assert all(is_guard(command) for command in guards)
    assert not any(command.startswith(("test ", "git ", "if ")) for command in commands[first_script:])


@pytest.mark.parametrize("path", GATED_BUILDSPECS, ids=lambda path: path.name)
def test_the_gated_buildspecs_carry_their_routing_values_instead_of_project_variables(path: Path) -> None:
    content = path.read_text(encoding="utf-8")
    placeholders = set(re.findall(r"\$\{([a-z_]+)\}", content))

    assert "${variables}" in content
    assert placeholders <= set(TEMPLATE_VALUES)
    assert "SOURCE_BRANCH" not in content
    assert load_buildspec(path)["env"]["variables"]["WEB_URL"] == "https://example.com"


def run_guards(commands: list[str], workdir: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["bash", "-c", "set -e\n" + "\n".join(commands)],  # noqa: S607
        cwd=workdir,
        env={"PATH": "/usr/bin:/bin", **env},
        capture_output=True,
        text=True,
        check=False,
    )


def make_plan_output(directory: Path) -> None:
    (directory / "build").mkdir(parents=True)
    (directory / "plan.tfplan").write_bytes(b"saved plan")
    (directory / "plan.env").write_text("STACK=production\nACTION=apply\n", encoding="utf-8")
    (directory / "build" / "sweeper.zip").write_bytes(b"lambda package")


def published_digest(tmp_path: Path) -> str:
    export = next(
        command
        for command in buildspec_commands(BUILDSPEC_DIR / "infra-plan.yml.tftpl")
        if command.startswith("export ")
    )
    make_plan_output(tmp_path / "plan-output")
    result = run_guards([export, 'printf "%s" "$PLAN_SHA256" > digest'], tmp_path, {})
    assert result.returncode == 0, result.stderr
    assert "PLAN_SHA256=" in result.stdout
    return (tmp_path / "digest").read_text(encoding="utf-8")


def apply_digest_guards() -> list[str]:
    return [
        command
        for command in buildspec_commands(BUILDSPEC_DIR / "infra-apply.yml.tftpl")
        if "PLAN_SHA256" in command or "CODEBUILD_SRC_DIR_PlanOutput" in command
    ]


@pytest.mark.parametrize("special", ["symlink", "fifo"])
def test_the_apply_refuses_a_plan_artifact_with_anything_but_files_and_directories(
    tmp_path: Path, special: str
) -> None:
    digest_value = published_digest(tmp_path)
    artifact = tmp_path / "artifact"
    shutil.copytree(tmp_path / "plan-output", artifact)
    if special == "symlink":
        (artifact / "build" / "link").symlink_to("/etc/passwd")
    else:
        os.mkfifo(artifact / "build" / "pipe")

    result = run_guards(
        apply_digest_guards(), tmp_path, {"PLAN_SHA256": digest_value, "CODEBUILD_SRC_DIR_PlanOutput": str(artifact)}
    )

    assert result.returncode != 0
    assert "holds something other than files and directories" in result.stderr


def test_the_apply_checks_the_artifact_kinds_before_hashing_it() -> None:
    guards = apply_digest_guards()
    kinds = next(index for index, command in enumerate(guards) if "! -type f ! -type d" in command)
    digest_check = next(index for index, command in enumerate(guards) if DIGEST in command)

    assert kinds < digest_check


def test_the_apply_accepts_exactly_the_plan_artifact_the_plan_stage_published(tmp_path: Path) -> None:
    digest_value = published_digest(tmp_path)
    artifact = tmp_path / "artifact"
    shutil.copytree(tmp_path / "plan-output", artifact)

    result = run_guards(
        apply_digest_guards(), tmp_path, {"PLAN_SHA256": digest_value, "CODEBUILD_SRC_DIR_PlanOutput": str(artifact)}
    )

    assert re.fullmatch(r"[0-9a-f]{64}", digest_value)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("tamper", ["plan", "env", "build", "extra", "digest", "missing"])
def test_the_apply_refuses_a_plan_artifact_that_differs_from_the_approved_digest(tmp_path: Path, tamper: str) -> None:
    digest_value = published_digest(tmp_path)
    artifact = tmp_path / "artifact"
    shutil.copytree(tmp_path / "plan-output", artifact)
    if tamper == "plan":
        (artifact / "plan.tfplan").write_bytes(b"another plan")
    elif tamper == "env":
        (artifact / "plan.env").write_text("STACK=production\nACTION=keys\n", encoding="utf-8")
    elif tamper == "build":
        (artifact / "build" / "sweeper.zip").write_bytes(b"another package")
    elif tamper == "extra":
        (artifact / "build" / "other.zip").write_bytes(b"extra")
    elif tamper == "digest":
        digest_value = "0" * 64
    else:
        digest_value = ""

    result = run_guards(
        apply_digest_guards(), tmp_path, {"PLAN_SHA256": digest_value, "CODEBUILD_SRC_DIR_PlanOutput": str(artifact)}
    )

    assert result.returncode != 0
    assert "refused - " in result.stderr


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"CODEBUILD_INITIATOR": "someone@example.com"}, "only the motionile-test-pipeline pipeline starts this build"),
        (
            {"CODEBUILD_INITIATOR": "codepipeline/another"},
            "only the motionile-test-pipeline pipeline starts this build",
        ),
    ],
)
def test_the_gated_buildspecs_refuse_a_build_the_pipeline_did_not_start(
    tmp_path: Path, env: dict[str, str], message: str
) -> None:
    for path in GATED_BUILDSPECS:
        result = run_guards(buildspec_commands(path)[:1], tmp_path, env)

        assert result.returncode != 0, path.name
        assert message in result.stderr, path.name


def test_the_gated_buildspecs_accept_their_own_pipeline(tmp_path: Path) -> None:
    for path in GATED_BUILDSPECS:
        result = run_guards(
            buildspec_commands(path)[:1], tmp_path, {"CODEBUILD_INITIATOR": "codepipeline/motionile-test-pipeline"}
        )

        assert result.returncode == 0, (path.name, result.stderr)


def test_the_gated_buildspecs_refuse_a_commit_that_predates_the_delivery(tmp_path: Path) -> None:
    baseline = next(command for command in ANCESTRY_COMMANDS if command.startswith("test -f"))

    refused = run_guards([baseline], tmp_path, {})
    (tmp_path / "deploy" / "codebuild").mkdir(parents=True)
    (tmp_path / BASELINE_MARKER).write_text("marker", encoding="utf-8")
    accepted = run_guards([baseline], tmp_path, {})

    assert refused.returncode != 0
    assert "predates the CodePipeline delivery" in refused.stderr
    assert accepted.returncode == 0
    assert (REPOSITORY_ROOT / BASELINE_MARKER).is_file()


def test_the_release_buildspec_cleans_up_in_a_finally_block() -> None:
    buildspec = load_buildspec(BUILDSPEC_DIR / "release.yml.tftpl")

    assert buildspec["phases"]["build"]["finally"] == ["bash deploy/scripts/codebuild-release.sh cleanup"]


def test_the_plan_buildspec_hands_only_the_plan_output_and_its_digest_to_the_apply_stage() -> None:
    plan = load_buildspec(BUILDSPEC_DIR / "infra-plan.yml.tftpl")
    apply = load_buildspec(BUILDSPEC_DIR / "infra-apply.yml.tftpl")
    plan_commands = buildspec_commands(BUILDSPEC_DIR / "infra-plan.yml.tftpl")
    apply_commands = buildspec_commands(BUILDSPEC_DIR / "infra-apply.yml.tftpl")

    assert plan["artifacts"] == {"base-directory": "plan-output", "files": ["**/*"]}
    assert plan["env"]["exported-variables"] == ["PLAN_SHA256"]
    assert plan_commands[-2] == "bash infra/scripts/codebuild-infra.sh plan"
    assert DIGEST in plan_commands[-1]
    assert apply_commands[-1] == "bash infra/scripts/codebuild-infra.sh apply"
    digest_check = next(index for index, command in enumerate(apply_commands) if DIGEST in command)
    first_script = next(index for index, command in enumerate(apply_commands) if command.startswith("bash "))
    assert digest_check < first_script
    assert "artifacts" not in apply


def test_the_infra_buildspec_of_the_first_run_is_the_seed() -> None:
    assert not (BUILDSPEC_DIR / "infra.yml").exists()
    assert buildspec_commands(BUILDSPEC_DIR / "seed.yml")[-1] == "bash infra/scripts/codebuild-infra.sh seed"


def test_the_ci_buildspec_runs_verify_gitleaks_and_the_configuration_scan() -> None:
    ci = CI_SCRIPT.read_text(encoding="utf-8")

    assert buildspec_commands(BUILDSPEC_DIR / "ci.yml") == ["bash deploy/scripts/codebuild-ci.sh"]
    assert '"$script_dir/install-build-tools.sh" "$tools_directory" node pnpm uv gitleaks trivy' in ci
    assert "\npnpm verify\n" in ci
    assert 'gitleaks git "$repository_root" --redact --verbose --exit-code 1 --log-opts=--all' in ci
    assert "readonly TRIVY_CONFIG_TARGETS=(infra deploy)" in ci
    assert "--severity HIGH,CRITICAL --exit-code 1 --ignorefile .trivyignore.yaml" in ci
    assert "aws " not in ci


def test_the_tool_pins_follow_the_versions_the_repository_uses() -> None:
    node_version = (REPOSITORY_ROOT / ".node-version").read_text(encoding="utf-8").strip()
    gitleaks = (REPOSITORY_ROOT / "scripts" / "run-gitleaks.sh").read_text(encoding="utf-8")
    dockerfile = (REPOSITORY_ROOT / "apps" / "server" / "Dockerfile").read_text(encoding="utf-8")

    assert install_pin("NODE_VERSION") == node_version
    assert f"zricethezav/gitleaks:v{install_pin('GITLEAKS_VERSION')}" in gitleaks
    assert f"ghcr.io/astral-sh/uv:{install_pin('UV_VERSION')} " in dockerfile
    for name in (
        "NODE_LINUX_X64_SHA256",
        "TRIVY_LINUX_64BIT_SHA256",
        "GITLEAKS_LINUX_X64_SHA256",
        "UV_LINUX_X64_SHA256",
    ):
        assert re.fullmatch(r"[0-9a-f]{64}", install_pin(name)), name


def test_package_json_pins_pnpm_by_digest_for_corepack() -> None:
    package = json.loads((REPOSITORY_ROOT / "package.json").read_text(encoding="utf-8"))
    installer = INSTALL_BUILD_TOOLS.read_text(encoding="utf-8")

    assert re.fullmatch(r"pnpm@[0-9]+\.[0-9]+\.[0-9]+\+sha512\.[0-9a-f]{128}", package["packageManager"])
    assert 'corepack" enable --install-directory "$install_directory/bin" pnpm' in installer
    assert "npm install --global" not in installer + RELEASE_SCRIPT.read_text(encoding="utf-8")


@pytest.mark.parametrize("tampered", ["archive", "sums"])
def test_install_build_tools_refuses_an_archive_that_does_not_match_the_pin(sandbox: Sandbox, tampered: str) -> None:
    version = install_pin("TRIVY_VERSION")
    archive = sandbox.stub_dir / "downloads" / f"trivy_{version}_Linux-64bit.tar.gz"
    archive.write_bytes(b"not the release")
    listed = install_pin("TRIVY_LINUX_64BIT_SHA256") if tampered == "archive" else hashlib.sha256(b"x").hexdigest()
    (sandbox.stub_dir / "downloads" / f"trivy_{version}_checksums.txt").write_text(
        f"{listed}  {archive.name}\n", encoding="utf-8"
    )
    install_directory = sandbox.stub_dir / "installed"

    result = sandbox.run(
        sandbox.root / "deploy" / "scripts" / "install-build-tools.sh", str(install_directory), "trivy"
    )

    assert result.returncode != 0
    assert "pinned digest" in result.stderr
    assert not (install_directory / "bin" / "trivy").exists()


def test_install_build_tools_refuses_an_unknown_tool(sandbox: Sandbox) -> None:
    result = sandbox.run(
        sandbox.root / "deploy" / "scripts" / "install-build-tools.sh", str(sandbox.stub_dir / "installed"), "docker"
    )

    assert result.returncode != 0
    assert "unknown tool 'docker'" in result.stderr
    assert not any(call.startswith("curl ") for call in sandbox.log)


def ssh_keygen_available() -> bool:
    return shutil.which("ssh-keygen") is not None


def run_generate_keys(sandbox: Sandbox, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return sandbox.run(
        sandbox.root / "infra" / "scripts" / "generate-keys.sh",
        "production",
        extra_env={"STUB_DEPLOY_KEY": "1", **(extra_env or {})},
    )


def public_pem_of(private_pem: bytes) -> str:
    return subprocess.run(
        ["openssl", "rsa", "-pubout"],  # noqa: S607
        input=private_pem,
        capture_output=True,
        check=True,
    ).stdout.decode()


def test_generate_keys_creates_both_pairs_once_and_never_overwrites_them(sandbox: Sandbox) -> None:
    assert ssh_keygen_available()

    first = run_generate_keys(sandbox)
    snapshot = {path.name: path.read_bytes() for path in sandbox.store.iterdir()}
    puts_after_first = sum(call.startswith("ssm put-parameter") for call in sandbox.log)
    second = run_generate_keys(sandbox)

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    assert puts_after_first == 4
    assert sum(call.startswith("ssm put-parameter") for call in sandbox.log) == 4
    assert {path.name: path.read_bytes() for path in sandbox.store.iterdir()} == snapshot
    assert not any("--overwrite" in call for call in sandbox.log)
    assert "keeping /motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY" in second.stdout
    assert "keeping /motionile/production/CLOUDFRONT_PRIVATE_KEY" in second.stdout


def test_generate_keys_stores_usable_keys_and_prints_only_public_values(sandbox: Sandbox) -> None:
    result = run_generate_keys(sandbox)

    ssh_private = sandbox.value("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY")
    ssh_public = sandbox.value("/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY")
    cloudfront_private = sandbox.value("/motionile/production/CLOUDFRONT_PRIVATE_KEY")
    cloudfront_public = sandbox.value("/motionile-deploy/production/CLOUDFRONT_PUBLIC_KEY_PEM")
    assert result.returncode == 0, result.stderr
    assert ssh_private is not None
    assert ssh_public is not None
    assert cloudfront_private is not None
    assert cloudfront_public is not None
    assert ssh_private.startswith("-----BEGIN OPENSSH PRIVATE KEY-----")
    assert re.fullmatch(r"ssh-ed25519 AAAA[A-Za-z0-9+/]+=* motionile-production-deploy", ssh_public)
    assert sandbox.type_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY") == "SecureString"
    assert sandbox.type_of("/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY") == "String"
    assert sandbox.type_of("/motionile/production/CLOUDFRONT_PRIVATE_KEY") == "SecureString"
    assert sandbox.type_of("/motionile-deploy/production/CLOUDFRONT_PUBLIC_KEY_PEM") == "String"
    assert "\n" not in cloudfront_private
    assert public_pem_of(base64.b64decode(cloudfront_private)) == cloudfront_public
    assert cloudfront_public.startswith("-----BEGIN PUBLIC KEY-----")
    assert ssh_public in result.stdout
    assert "-----BEGIN PUBLIC KEY-----" in result.stdout
    for private in (ssh_private, cloudfront_private):
        assert private.splitlines()[1 if private.startswith("-----") else 0][:40] not in result.stdout + result.stderr
        assert all(private.strip() not in call for call in sandbox.log)


def test_generate_keys_stores_the_ssh_key_only_under_the_deploy_key(sandbox: Sandbox) -> None:
    result = run_generate_keys(sandbox)

    assert result.returncode == 0, result.stderr
    assert (
        sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY")
        == "alias/motionile-production-deploy-parameters"
    )
    assert sandbox.key_of("/motionile/production/CLOUDFRONT_PRIVATE_KEY") == "alias/aws/ssm"


def test_generate_keys_refuses_to_run_without_the_deploy_key(sandbox: Sandbox) -> None:
    result = run_generate_keys(sandbox, {"STUB_DEPLOY_KEY": ""})

    assert result.returncode != 0
    assert "alias/motionile-production-deploy-parameters does not exist" in result.stderr
    assert not any(call.startswith("ssm put-parameter") for call in sandbox.log)
    assert list(sandbox.store.iterdir()) == []


def test_generate_keys_derives_a_missing_public_half_from_its_private_key(sandbox: Sandbox) -> None:
    assert run_generate_keys(sandbox).returncode == 0
    public_name = "/motionile-deploy/production/CLOUDFRONT_PUBLIC_KEY_PEM"
    original = sandbox.value(public_name)
    for suffix in (".value", ".type", ".key"):
        sandbox.stored_path(public_name).with_suffix(suffix).unlink()
    private_before = sandbox.value("/motionile/production/CLOUDFRONT_PRIVATE_KEY")

    result = run_generate_keys(sandbox)

    assert result.returncode == 0, result.stderr
    assert sandbox.value(public_name) == original
    assert sandbox.value("/motionile/production/CLOUDFRONT_PRIVATE_KEY") == private_before


def test_generate_keys_refuses_a_public_key_without_its_private_key(sandbox: Sandbox) -> None:
    sandbox.put(
        "/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY", "ssh-ed25519 AAAAexisting", parameter_type="String"
    )

    result = run_generate_keys(sandbox)

    assert result.returncode != 0
    assert "exists without" in result.stderr
    assert not any(call.startswith("ssm put-parameter") for call in sandbox.log)


def run_infra(sandbox: Sandbox, mode: str, stack: str, action: str, **extra: str) -> subprocess.CompletedProcess[str]:
    return sandbox.run(
        sandbox.root / "infra" / "scripts" / "codebuild-infra.sh",
        mode,
        extra_env={
            "STACK": stack,
            "ACTION": action,
            "STATE_BUCKET": STATE_BUCKET,
            "SOURCE_COMMIT": COMMIT,
            "PLAN_OUTPUT_DIRECTORY": str(sandbox.stub_dir / "plan-output"),
            "CODEBUILD_SRC_DIR_PlanOutput": str(sandbox.stub_dir / "plan-output"),
            "STATE_UPLOAD_DELAY_SECONDS": "0",
            **extra,
        },
    )


def tofu_calls(sandbox: Sandbox) -> list[str]:
    return [call for call in sandbox.log if call.startswith("tofu ")]


def write_tfvars(sandbox: Sandbox) -> None:
    config = sandbox.s3 / STATE_BUCKET / "config"
    config.mkdir(parents=True)
    (config / "production.tfvars").write_text('domain = "example.com"\n', encoding="utf-8")


def plan_output(sandbox: Sandbox) -> Path:
    return sandbox.stub_dir / "plan-output"


def test_an_environment_without_its_tfvars_fails_before_opentofu_runs(sandbox: Sandbox) -> None:
    (sandbox.s3 / STATE_BUCKET).mkdir()

    result = run_infra(sandbox, "plan", "production", "apply")

    assert result.returncode != 0
    assert f"s3://{STATE_BUCKET}/config/production.tfvars is missing" in result.stderr
    assert tofu_calls(sandbox) == []


def test_the_plan_stage_saves_the_plan_its_lambda_packages_and_what_it_was_made_for(sandbox: Sandbox) -> None:
    write_tfvars(sandbox)

    result = run_infra(sandbox, "plan", "production", "apply", STUB_BUILD_PACKAGE="sweeper.zip")

    calls = tofu_calls(sandbox)
    output = plan_output(sandbox)
    assert result.returncode == 0, result.stderr
    assert len(calls) == 2
    assert "init -input=false -lockfile=readonly" in calls[0]
    assert f"-backend-config=bucket={STATE_BUCKET}" in calls[0]
    assert re.search(rf"plan -input=false -var-file=\S+/production\.tfvars -out={output}/plan\.tfplan", calls[1])
    assert "-target" not in calls[1]
    assert (output / "plan.env").read_text(encoding="utf-8") == f"STACK=production\nACTION=apply\nCOMMIT={COMMIT}\n"
    assert (output / "build" / "sweeper.zip").read_text(encoding="utf-8") == "lambda package\n"
    assert not any(call.startswith("codepipeline") for call in sandbox.log)
    assert not any(call.startswith("ssm ") for call in sandbox.log)


def test_a_plan_only_execution_only_plans_and_never_touches_the_pipeline(sandbox: Sandbox) -> None:
    write_tfvars(sandbox)

    result = run_infra(sandbox, "plan", "production", "plan")

    assert result.returncode == 0, result.stderr
    assert "the Approve stage condition ends the execution after this stage" in result.stdout
    assert not any(call.startswith("codepipeline") for call in sandbox.log)
    assert "codepipeline" not in INFRA_SCRIPT.read_text(encoding="utf-8").replace("CodePipeline", "")
    assert not any(" apply " in call for call in tofu_calls(sandbox))


def test_the_keys_plan_targets_only_the_deploy_parameter_key(sandbox: Sandbox) -> None:
    write_tfvars(sandbox)

    result = run_infra(sandbox, "plan", "production", "keys")

    plan = tofu_calls(sandbox)[1]
    assert result.returncode == 0, result.stderr
    assert "-target=module.environment.module.deploy_parameter_key" in plan
    assert not any(call.startswith(("ssm put-parameter", "codepipeline")) for call in sandbox.log)


def test_the_plan_stage_refuses_a_checkout_other_than_the_pipeline_source(sandbox: Sandbox) -> None:
    write_tfvars(sandbox)

    result = run_infra(sandbox, "plan", "production", "apply", SOURCE_COMMIT=OTHER_COMMIT)

    assert result.returncode != 0
    assert f"the checkout is {COMMIT} but the pipeline source is {OTHER_COMMIT}" in result.stderr
    assert tofu_calls(sandbox) == []


def make_plan(sandbox: Sandbox, stack: str = "production", action: str = "apply", commit: str = COMMIT) -> None:
    output = plan_output(sandbox)
    (output / "build").mkdir(parents=True)
    (output / "plan.tfplan").write_text("saved plan\n", encoding="utf-8")
    (output / "build" / "sweeper.zip").write_text("lambda package\n", encoding="utf-8")
    (output / "plan.env").write_text(f"STACK={stack}\nACTION={action}\nCOMMIT={commit}\n", encoding="utf-8")


def test_the_apply_stage_applies_exactly_the_saved_plan_and_moves_deploy_secrets_off_the_default_key(
    sandbox: Sandbox,
) -> None:
    make_plan(sandbox)
    deploy_key = "alias/motionile-production-deploy-parameters"
    sandbox.put("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY", PRIVATE_KEY)
    sandbox.put("/motionile-deploy/production/DATABASE_MIGRATION_URL", MIGRATION_URL, key=deploy_key)
    sandbox.put("/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY", "ssh-ed25519 AAAA", parameter_type="String")

    result = run_infra(sandbox, "apply", "production", "apply", STUB_DEPLOY_KEY="1")

    calls = tofu_calls(sandbox)
    directory = sandbox.root / "infra" / "aws" / "envs" / "production"
    assert result.returncode == 0, result.stderr
    assert not any(" plan " in call for call in calls)
    assert calls[1].startswith(f"tofu -chdir={directory} apply -input=false {plan_output(sandbox)}/plan.tfplan")
    assert (directory / ".terraform" / "build" / "sweeper.zip").read_text(encoding="utf-8") == "lambda package\n"
    assert sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY") == deploy_key
    assert sandbox.value("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY") == PRIVATE_KEY
    assert sandbox.type_of("/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY") == "String"
    ssm_writes = [call for call in sandbox.log if call.startswith(("ssm put-parameter", "ssm delete-parameter"))]
    assert len(ssm_writes) == 2
    assert ssm_writes[0].startswith("ssm delete-parameter --name /motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY")
    assert ssm_writes[1].startswith("ssm put-parameter --name /motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY")
    assert f"--key-id {deploy_key}" in ssm_writes[1]
    assert "--overwrite" not in ssm_writes[1]
    assert "leaving no version under alias/aws/ssm" in result.stdout
    assert "private-key-material" not in result.stdout + result.stderr
    assert "owner-secret" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("planned", "message"),
    [
        ({"stack": "staging"}, "STACK=staging, not production"),
        ({"action": "keys"}, "ACTION=keys, not apply"),
        ({"commit": OTHER_COMMIT}, f"COMMIT={OTHER_COMMIT}, not {COMMIT}"),
    ],
    ids=["stack", "action", "commit"],
)
def test_the_apply_stage_refuses_a_plan_made_for_something_else(
    sandbox: Sandbox, planned: dict[str, str], message: str
) -> None:
    make_plan(sandbox, **planned)

    result = run_infra(sandbox, "apply", "production", "apply")

    assert result.returncode != 0
    assert message in result.stderr
    assert tofu_calls(sandbox) == []


def test_the_apply_stage_never_applies_a_plan_only_execution(sandbox: Sandbox) -> None:
    make_plan(sandbox, action="plan")

    result = run_infra(sandbox, "apply", "production", "plan")

    assert result.returncode != 0
    assert "ACTION=plan never applies" in result.stderr
    assert tofu_calls(sandbox) == []


def test_the_apply_stage_refuses_a_plan_directory_other_than_the_artifact(sandbox: Sandbox, tmp_path: Path) -> None:
    make_plan(sandbox)
    elsewhere = tmp_path / "elsewhere"
    shutil.copytree(plan_output(sandbox), elsewhere)

    result = run_infra(sandbox, "apply", "production", "apply", PLAN_DIRECTORY=str(elsewhere))

    assert result.returncode != 0
    assert "PLAN_DIRECTORY must be the PlanOutput artifact" in result.stderr
    assert tofu_calls(sandbox) == []


def test_the_apply_stage_accepts_a_plan_directory_that_is_the_artifact(sandbox: Sandbox) -> None:
    make_plan(sandbox)

    result = run_infra(sandbox, "apply", "production", "apply", PLAN_DIRECTORY=str(plan_output(sandbox)))

    assert result.returncode == 0, result.stderr


def test_the_apply_stage_without_a_saved_plan_applies_nothing(sandbox: Sandbox) -> None:
    result = run_infra(sandbox, "apply", "production", "apply")

    assert result.returncode != 0
    assert "applies only the PlanOutput artifact" in result.stderr
    assert tofu_calls(sandbox) == []


def test_a_failed_environment_apply_reencrypts_nothing(sandbox: Sandbox) -> None:
    make_plan(sandbox)
    sandbox.put("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY", PRIVATE_KEY)

    result = run_infra(sandbox, "apply", "production", "apply", STUB_DEPLOY_KEY="1", FAIL_APPLY="1")

    assert result.returncode != 0
    assert sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY") == "alias/aws/ssm"
    assert not any(call.startswith("ssm delete-parameter") for call in sandbox.log)


def test_the_keys_apply_creates_the_deploy_key_first_and_then_generates_the_keys(sandbox: Sandbox) -> None:
    make_plan(sandbox, action="keys")

    result = run_infra(sandbox, "apply", "production", "keys", STUB_DEPLOY_KEY="1")

    apply_index = first_index(sandbox, lambda call: call.startswith("tofu ") and " apply " in call)
    first_put = first_index(sandbox, lambda call: call.startswith("ssm put-parameter"))
    assert result.returncode == 0, result.stderr
    assert apply_index < first_put
    assert sandbox.value("/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY") is not None
    assert (
        sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY")
        == "alias/motionile-production-deploy-parameters"
    )


def test_the_seed_starts_empty_and_saves_its_state_in_the_new_bucket(sandbox: Sandbox) -> None:
    result = run_infra(sandbox, "seed", "bootstrap", "", STUB_CREATE_BUCKET=STATE_BUCKET)

    calls = tofu_calls(sandbox)
    assert result.returncode == 0, result.stderr
    assert "init -input=false -lockfile=readonly state=absent" in calls[0]
    assert "-backend-config" not in calls[0]
    assert " plan " in calls[1]
    assert " apply " in calls[2]
    saved = sandbox.s3 / STATE_BUCKET / "bootstrap" / "terraform.tfstate"
    assert json.loads(saved.read_text(encoding="utf-8")) == {"serial": 1}


def test_the_seed_refuses_an_environment(sandbox: Sandbox) -> None:
    result = run_infra(sandbox, "seed", "production", "")

    assert result.returncode != 0
    assert "seed applies only STACK=bootstrap" in result.stderr
    assert tofu_calls(sandbox) == []


def test_a_bootstrap_plan_never_writes_the_saved_state(sandbox: Sandbox) -> None:
    saved = sandbox.s3 / STATE_BUCKET / "bootstrap" / "terraform.tfstate"
    saved.parent.mkdir(parents=True)
    saved.write_text('{"serial": 1}\n', encoding="utf-8")

    result = run_infra(sandbox, "plan", "bootstrap", "apply", STUB_STATE_SERIAL="2")

    assert result.returncode == 0, result.stderr
    assert all(call.endswith("state=present") for call in tofu_calls(sandbox))
    assert not any(" apply " in call for call in tofu_calls(sandbox))
    assert json.loads(saved.read_text(encoding="utf-8")) == {"serial": 1}


def test_a_bootstrap_apply_starts_from_the_saved_state_and_saves_the_new_one(sandbox: Sandbox) -> None:
    saved = sandbox.s3 / STATE_BUCKET / "bootstrap" / "terraform.tfstate"
    saved.parent.mkdir(parents=True)
    saved.write_text('{"serial": 1}\n', encoding="utf-8")
    make_plan(sandbox, stack="bootstrap")

    result = run_infra(sandbox, "apply", "bootstrap", "apply", STUB_STATE_SERIAL="2")

    assert result.returncode == 0, result.stderr
    assert all(call.endswith("state=present") for call in tofu_calls(sandbox))
    assert json.loads(saved.read_text(encoding="utf-8")) == {"serial": 2}


def test_a_bootstrap_apply_that_cannot_save_its_state_retries_and_never_prints_it(sandbox: Sandbox) -> None:
    saved = sandbox.s3 / STATE_BUCKET / "bootstrap" / "terraform.tfstate"
    saved.parent.mkdir(parents=True)
    saved.write_text('{"serial": 1}\n', encoding="utf-8")
    make_plan(sandbox, stack="bootstrap")

    result = run_infra(
        sandbox, "apply", "bootstrap", "apply", STUB_STATE_SERIAL="7", FAIL_S3_UPLOAD="1", STATE_UPLOAD_ATTEMPTS="3"
    )

    uploads = [call for call in sandbox.log if call.startswith("s3 cp") and "s3://" in call.split()[-1]]
    assert result.returncode != 0
    assert len(uploads) == 3
    assert '"serial": 7' not in result.stdout + result.stderr
    assert "BEGIN BOOTSTRAP STATE" not in result.stdout
    assert "the bootstrap state was not saved" in result.stdout
    assert json.loads(saved.read_text(encoding="utf-8")) == {"serial": 1}


@pytest.mark.parametrize(
    ("stack", "action", "message"),
    [("ops", "plan", "STACK must be"), ("production", "destroy", "ACTION must be"), ("bootstrap", "keys", "keys")],
)
def test_the_infra_script_refuses_unknown_stacks_and_actions(
    sandbox: Sandbox, stack: str, action: str, message: str
) -> None:
    result = run_infra(sandbox, "plan", stack, action)

    assert result.returncode != 0
    assert message in result.stderr
    assert tofu_calls(sandbox) == []


def test_the_infra_script_refuses_an_unknown_mode(sandbox: Sandbox) -> None:
    result = run_infra(sandbox, "destroy", "production", "apply")

    assert result.returncode == 2
    assert tofu_calls(sandbox) == []


def opentofu_pin() -> tuple[str, str]:
    script = INSTALL_OPENTOFU.read_text(encoding="utf-8")
    version = re.search(r'^readonly TOFU_VERSION="([0-9.]+)"$', script, re.MULTILINE)
    digest_match = re.search(r'^readonly TOFU_LINUX_AMD64_SHA256="([0-9a-f]{64})"$', script, re.MULTILINE)
    assert version is not None
    assert digest_match is not None
    return version.group(1), digest_match.group(1)


def test_the_opentofu_pin_matches_the_version_infra_aws_requires() -> None:
    version, _ = opentofu_pin()

    for root in ("bootstrap", "envs/staging", "envs/production"):
        versions = (REPOSITORY_ROOT / "infra" / "aws" / root / "versions.tf").read_text(encoding="utf-8")
        assert f'required_version = "~> {version}"' in versions, root


@pytest.mark.parametrize("tampered", ["archive", "sums"])
def test_install_opentofu_refuses_an_archive_that_does_not_match_the_pin(sandbox: Sandbox, tampered: str) -> None:
    version, pinned = opentofu_pin()
    archive = sandbox.stub_dir / "downloads" / f"tofu_{version}_linux_amd64.zip"
    archive.write_bytes(b"not the release")
    listed = pinned if tampered == "archive" else hashlib.sha256(b"not the release").hexdigest()
    (sandbox.stub_dir / "downloads" / f"tofu_{version}_SHA256SUMS").write_text(
        f"{listed}  {archive.name}\n", encoding="utf-8"
    )
    install_directory = sandbox.stub_dir / "installed"

    result = sandbox.run(sandbox.root / "infra" / "scripts" / "install-opentofu.sh", str(install_directory))

    assert result.returncode != 0
    assert "pinned digest" in result.stderr
    assert not (install_directory / "tofu").exists()


def test_put_parameters_stores_hf_token_where_only_the_deploy_roles_read_it(sandbox: Sandbox, tmp_path: Path) -> None:
    values = tmp_path / "production.env"
    values.write_text(f"HF_TOKEN={HUGGING_FACE_VALUE}\n", encoding="utf-8")

    result = sandbox.run(sandbox.root / "infra" / "scripts" / "put-parameters.sh", "production", str(values))

    assert result.returncode == 0, result.stderr
    assert sandbox.value("/motionile-deploy/production/HF_TOKEN") == HUGGING_FACE_VALUE
    assert sandbox.key_of("/motionile-deploy/production/HF_TOKEN") == "alias/motionile-production-deploy-parameters"
    assert HUGGING_FACE_VALUE not in result.stdout + result.stderr


@pytest.mark.parametrize("name", ["DEPLOY_SSH_PRIVATE_KEY", "DEPLOY_SSH_PUBLIC_KEY", "CLOUDFRONT_PUBLIC_KEY_PEM"])
def test_put_parameters_refuses_the_generated_key_pairs(sandbox: Sandbox, tmp_path: Path, name: str) -> None:
    values = tmp_path / "production.env"
    values.write_text(f"{name}=value\n", encoding="utf-8")

    result = sandbox.run(sandbox.root / "infra" / "scripts" / "put-parameters.sh", "production", str(values))

    assert result.returncode != 0
    assert "generate-keys.sh" in result.stderr
    assert not any(call.startswith("ssm put-parameter") for call in sandbox.log)


def test_put_parameters_accepts_a_pinned_host_key_line_with_the_deploy_key(sandbox: Sandbox, tmp_path: Path) -> None:
    values = tmp_path / "production.env"
    values.write_text("DEPLOY_SSH_KNOWN_HOSTS=203.0.113.10 ssh-ed25519 AAAA\n", encoding="utf-8")

    result = sandbox.run(sandbox.root / "infra" / "scripts" / "put-parameters.sh", "production", str(values))

    assert result.returncode == 0, result.stderr
    assert sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_KNOWN_HOSTS") == (
        "alias/motionile-production-deploy-parameters"
    )


def load_sweeper() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ssh_rule_sweeper", SWEEPER)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakePaginator:
    def __init__(self, rules: list[dict[str, Any]]) -> None:
        self.rules = rules
        self.filters: list[Any] = []

    def paginate(self, **arguments: Any) -> list[dict[str, Any]]:
        self.filters.append(arguments["Filters"])
        return [{"SecurityGroupRules": self.rules[:1]}, {"SecurityGroupRules": self.rules[1:]}]


class FakeEc2:
    def __init__(self, rules: list[dict[str, Any]]) -> None:
        self.paginator = FakePaginator(rules)
        self.revoked: list[dict[str, Any]] = []

    def get_paginator(self, name: str) -> FakePaginator:
        assert name == "describe_security_group_rules"
        return self.paginator

    def revoke_security_group_ingress(self, **arguments: Any) -> None:
        self.revoked.append(arguments)


class FakeSns:
    def __init__(self) -> None:
        self.published: list[dict[str, Any]] = []

    def publish(self, **arguments: Any) -> None:
        self.published.append(arguments)


class FakeCodeBuild:
    def __init__(self, statuses: dict[str, str]) -> None:
        self.statuses = statuses
        self.requested: list[list[str]] = []

    def batch_get_builds(self, ids: list[str]) -> dict[str, Any]:
        self.requested.append(ids)
        return {
            "builds": [
                {"id": build_id, "buildStatus": self.statuses[build_id]}
                for build_id in ids
                if build_id in self.statuses
            ]
        }


NOW = 1_800_000_000
MAX_AGE = 10_800
RELEASE_PROJECT = "motionile-staging-release"
RUNNING = f"{RELEASE_PROJECT}:11111111-1111-4111-8111-111111111111"
FINISHED = f"{RELEASE_PROJECT}:22222222-2222-4222-8222-222222222222"


def ssh_rule(rule_id: str, cidr: str, description: str, *, egress: bool = False) -> dict[str, Any]:
    return {
        "SecurityGroupRuleId": rule_id,
        "IsEgress": egress,
        "IpProtocol": "tcp",
        "FromPort": 22,
        "ToPort": 22,
        "CidrIpv4": cidr,
        "Description": description,
    }


def run_sweeper(
    rules: list[dict[str, Any]], statuses: dict[str, str]
) -> tuple[list[str], FakeEc2, FakeSns, FakeCodeBuild]:
    sweeper = load_sweeper()
    sweep = cast(Callable[..., list[str]], sweeper.sweep)
    target = sweeper.SweepTarget(
        "sg-0123456789abcdef0", "arn:aws:sns:ap-south-1:123456789012:alerts", MAX_AGE, RELEASE_PROJECT
    )
    ec2 = FakeEc2(rules)
    sns = FakeSns()
    codebuild = FakeCodeBuild(statuses)
    revoked = sweep({"ec2": ec2, "sns": sns, "codebuild": codebuild}, target, NOW)
    return revoked, ec2, sns, codebuild


def revoked_cidrs(ec2: FakeEc2) -> list[str]:
    return [call["IpPermissions"][0]["IpRanges"][0]["CidrIp"] for call in ec2.revoked]


def test_the_sweeper_keeps_the_rule_of_a_running_release_and_revokes_finished_ones() -> None:
    rules = [
        ssh_rule("sgr-running", "192.0.2.1/32", f"codebuild-{NOW - 60}-{RUNNING}"),
        ssh_rule("sgr-finished", "192.0.2.2/32", f"codebuild-{NOW - 60}-{FINISHED}"),
        ssh_rule("sgr-unknown", "192.0.2.3/32", f"codebuild-{NOW - 60}-{RELEASE_PROJECT}:gone"),
        ssh_rule("sgr-foreign", "192.0.2.4/32", f"codebuild-{NOW - 60}-motionile-ci:33333333"),
    ]

    revoked, ec2, sns, codebuild = run_sweeper(rules, {RUNNING: "IN_PROGRESS", FINISHED: "SUCCEEDED"})

    assert codebuild.requested == [sorted([RUNNING, FINISHED, f"{RELEASE_PROJECT}:gone"])]
    assert revoked_cidrs(ec2) == ["192.0.2.2/32", "192.0.2.3/32", "192.0.2.4/32"]
    assert [entry.split()[0] for entry in revoked] == ["sgr-finished", "sgr-unknown", "sgr-foreign"]
    assert len(sns.published) == 1
    assert json.loads(sns.published[0]["Message"])["revoked"] == revoked
    assert all(call["GroupId"] == "sg-0123456789abcdef0" for call in ec2.revoked)


def test_the_sweeper_revokes_a_running_release_rule_past_the_age_limit_or_with_a_bad_time() -> None:
    rules = [
        ssh_rule("sgr-old", "192.0.2.1/32", f"codebuild-{NOW - MAX_AGE - 1}-{RUNNING}"),
        ssh_rule("sgr-future", "192.0.2.2/32", f"codebuild-{NOW + 1}-{RUNNING}"),
        ssh_rule("sgr-legacy", "192.0.2.3/32", "codebuild-41"),
        ssh_rule("sgr-garbage", "192.0.2.4/32", f"codebuild-soon-{RUNNING}"),
        ssh_rule("sgr-fresh", "192.0.2.5/32", f"codebuild-{NOW}-{RUNNING}"),
    ]

    revoked, ec2, _, _ = run_sweeper(rules, {RUNNING: "IN_PROGRESS"})

    assert revoked_cidrs(ec2) == ["192.0.2.1/32", "192.0.2.2/32", "192.0.2.3/32", "192.0.2.4/32"]
    assert "sgr-fresh" not in " ".join(revoked)


def test_the_sweeper_touches_only_tcp_port_22_ingress_rules_named_codebuild() -> None:
    rules = [
        ssh_rule("sgr-github", "192.0.2.1/32", f"github-run-{NOW - MAX_AGE - 1}"),
        {**ssh_rule("sgr-https", "0.0.0.0/0", "codebuild-1-x"), "FromPort": 443, "ToPort": 443},
        {**ssh_rule("sgr-udp", "0.0.0.0/0", "codebuild-1-x"), "IpProtocol": "udp"},
        {**ssh_rule("sgr-all", "0.0.0.0/0", "codebuild-1-x"), "IpProtocol": "-1", "FromPort": -1, "ToPort": -1},
        {**ssh_rule("sgr-range", "0.0.0.0/0", "codebuild-1-x"), "FromPort": 20, "ToPort": 25},
        ssh_rule("sgr-egress", "0.0.0.0/0", "codebuild-1-x", egress=True),
        {**ssh_rule("sgr-ipv6", "", "codebuild-1-x"), "CidrIpv4": None},
    ]

    revoked, ec2, sns, codebuild = run_sweeper(rules, {})

    assert revoked == []
    assert ec2.revoked == []
    assert sns.published == []
    assert codebuild.requested == []
    assert ec2.paginator.filters == [[{"Name": "group-id", "Values": ["sg-0123456789abcdef0"]}]]


def test_the_sweeper_revokes_only_tcp_port_22_for_the_rule_cidr() -> None:
    _, ec2, _, _ = run_sweeper([ssh_rule("sgr-old", "192.0.2.1/32", "codebuild-1-x")], {})

    assert ec2.revoked == [
        {
            "GroupId": "sg-0123456789abcdef0",
            "IpPermissions": [
                {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "192.0.2.1/32"}]}
            ],
        }
    ]


def test_the_sweeper_and_the_release_agree_on_the_rule_description() -> None:
    release = RELEASE_SCRIPT.read_text(encoding="utf-8")

    assert '"codebuild-$(date -u +%s)-${CODEBUILD_BUILD_ID:-manual}"' in release
    revoked, _, _, _ = run_sweeper(
        [ssh_rule("sgr-new", "192.0.2.9/32", f"codebuild-{NOW}-{RUNNING}")], {RUNNING: "IN_PROGRESS"}
    )
    assert revoked == []

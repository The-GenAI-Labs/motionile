import base64
import hashlib
import io
import json
import re
import shutil
import stat
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPOSITORY_ROOT / "deploy"
INFRA_SCRIPTS = REPOSITORY_ROOT / "infra" / "scripts"
WORKFLOWS = REPOSITORY_ROOT / ".github" / "workflows"
RELEASE_SCRIPT = DEPLOY_DIR / "scripts" / "codebuild-release.sh"
INFRA_SCRIPT = INFRA_SCRIPTS / "codebuild-infra.sh"
GENERATE_KEYS = INFRA_SCRIPTS / "generate-keys.sh"
INSTALL_OPENTOFU = INFRA_SCRIPTS / "install-opentofu.sh"
PUT_PARAMETERS = INFRA_SCRIPTS / "put-parameters.sh"
BUILDSPECS = (DEPLOY_DIR / "codebuild" / "infra.yml", DEPLOY_DIR / "codebuild" / "release.yml")
CODEBUILD_SCRIPTS = (RELEASE_SCRIPT, INFRA_SCRIPT, GENERATE_KEYS, INSTALL_OPENTOFU)
COMMIT = "0123456789abcdef0123456789abcdef01234567"
RELEASE = "sha-0123456789ab"
REGISTRY = "123456789012.dkr.ecr.ap-south-1.amazonaws.com"
DEPLOY_HOST = "203.0.113.10"
BUILD_IP = "198.51.100.7"
HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHostKeyOfTheInstanceForTests0123456789abcd"
MIGRATION_URL = "postgresql://motionile:owner-secret@db.example/motionile?sslmode=verify-full"
PRIVATE_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nprivate-key-material\n-----END OPENSSH PRIVATE KEY-----\n"
HUGGING_FACE_VALUE = "hf_value-for-tests"
STATE_BUCKET = "motionile-tofu-state-123456789012"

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
    --parameter-filters) filters="$2"; shift ;;
    --bucket) bucket="$2"; shift ;;
    --key) object_key="$2"; shift ;;
    --repository-name) repository="$2"; shift ;;
  esac
  shift
done
stored() { printf '%s/%s' "$STUB_STORE" "$(printf '%s' "$1" | tr '/' '%')"; }
s3_path() { local location="${1#s3://}"; printf '%s/%s' "$STUB_S3" "$location"; }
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
    if [[ -f "$path.value" && "$overwrite" != "yes" ]]; then
      echo "An error occurred (ParameterAlreadyExists) when calling the PutParameter operation" >&2
      exit 254
    fi
    cp "${value#file://}" "$path.value"
    printf '%s' "$type" > "$path.type"
    : > "$path.key"
    [[ "$type" == "SecureString" ]] && printf '%s' "${key_id:-alias/aws/ssm}" > "$path.key"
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
      destination=$(s3_path "$destination")
      bucket_directory="${destination#"$STUB_S3"/}"
      [[ -d "$STUB_S3/${bucket_directory%%/*}" ]] || exit 1
      mkdir -p "$(dirname "$destination")"
    fi
    cp "$source" "$destination"
    ;;
  "ecr get-login-password") echo token ;;
  "ecr describe-images")
    [[ -n "${STUB_IMAGES_EXIST:-}" || -f "$STUB_DIR/pushed-$(printf '%s' "$repository" | tr '/' '_')" ]] || exit 254
    ;;
  "ec2 get-console-output") cat "$STUB_CONSOLE" ;;
  "ec2 authorize-security-group-ingress") [[ -z "${FAIL_AUTHORIZE:-}" ]] || exit 254 ;;
esac
exit 0
"""

DOCKER_STUB = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_LOG"
case "$1" in
  login) cat >/dev/null ;;
  push)
    reference="${2##* }"
    repository="${reference#*/}"
    repository="${repository%%:*}"
    touch "$STUB_DIR/pushed-$(printf '%s' "$repository" | tr '/' '_')"
    ;;
  buildx)
    if [[ "$2" == "build" ]]; then
      for argument in "$@"; do
        case "$argument" in id=HF_TOKEN,src=*) cp "${argument#id=HF_TOKEN,src=}" "$STUB_DIR/secret-seen" ;; esac
      done
    fi
    ;;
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


@dataclass
class Sandbox:
    root: Path
    stub_dir: Path
    env: dict[str, str]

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
        ("ssh", SSH_STUB),
        ("rsync", RSYNC_STUB),
        ("curl", CURL_STUB),
        ("tofu", TOFU_STUB),
    ):
        write_stub(bin_dir / name, content)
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
        "ARTIFACT_BUCKET": "motionile-staging-123456789012-release-artifacts",
        "BUILDCACHE_REPOSITORY": f"{environment}/buildcache",
        "CODEBUILD_RESOLVED_SOURCE_VERSION": COMMIT,
        "CODEBUILD_BUILD_NUMBER": "42",
        "RELEASE_WORK_DIR": str(sandbox.stub_dir / "work"),
        "RELEASE_SSH_ATTEMPTS": "2",
        "RELEASE_SSH_DELAY_SECONDS": "0",
        "STUB_IMAGES_EXIST": "1",
    }


def seed_release_parameters(sandbox: Sandbox, environment: str = "staging", known_hosts: bool = True) -> None:
    deploy_key = f"alias/motionile-{environment}-deploy-parameters"
    sandbox.put(f"/motionile-deploy/{environment}/DATABASE_MIGRATION_URL", MIGRATION_URL, key=deploy_key)
    sandbox.put(f"/motionile-deploy/{environment}/DEPLOY_SSH_PRIVATE_KEY", PRIVATE_KEY, key=deploy_key)
    sandbox.put(f"/motionile-deploy/{environment}/HF_TOKEN", HUGGING_FACE_VALUE, key=deploy_key)
    if known_hosts:
        sandbox.put(
            f"/motionile-deploy/{environment}/DEPLOY_SSH_KNOWN_HOSTS", f"{DEPLOY_HOST} {HOST_KEY}", key=deploy_key
        )


NODE_TOOL_STUB = """#!/usr/bin/env bash
printf '%s %s WEB_BASE_URL=%s CI=%s\\n' "$(basename "$0")" "$*" "${WEB_BASE_URL:-}" "${CI:-}" >> "$STUB_LOG"
[[ "$(basename "$0")" == "pnpm" && "$*" == *"run smoke"* && -n "${FAIL_SMOKE:-}" ]] && exit 1
[[ "$1" == "--version" ]] && echo 0.0.0
exit 0
"""


def provide_node(sandbox: Sandbox) -> None:
    version = (REPOSITORY_ROOT / ".node-version").read_text(encoding="utf-8").strip()
    archive_name = f"node-v{version}-linux-x64.tar.xz"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as archive:
        for tool in ("node", "npm", "pnpm"):
            data = NODE_TOOL_STUB.encode()
            member = tarfile.TarInfo(f"node-v{version}-linux-x64/bin/{tool}")
            member.size = len(data)
            member.mode = 0o755
            archive.addfile(member, io.BytesIO(data))
    downloads = sandbox.stub_dir / "downloads"
    (downloads / archive_name).write_bytes(buffer.getvalue())
    digest = hashlib.sha256(buffer.getvalue()).hexdigest()
    (downloads / "SHASUMS256.txt").write_text(f"{'0' * 64}  other.tar.xz\n{digest}  {archive_name}\n", encoding="utf-8")


def run_release(sandbox: Sandbox, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    provide_node(sandbox)
    script = sandbox.root / "deploy" / "scripts" / "codebuild-release.sh"
    return sandbox.run(script, extra_env={**release_env(sandbox), **(extra_env or {})})


def ingress_calls(sandbox: Sandbox, operation: str) -> list[str]:
    return [call for call in sandbox.log if call.startswith(f"ec2 {operation}-security-group-ingress")]


def test_the_release_pipes_the_tag_the_release_and_the_owner_url_to_deploy_sh_on_stdin(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox)

    ssh_calls = [call for call in sandbox.log if call.startswith("ssh ") and not call.endswith(" true")]
    assert (sandbox.stub_dir / "ssh-stdin").read_text(encoding="utf-8") == f"{COMMIT} {RELEASE}\n{MIGRATION_URL}\n"
    assert len(ssh_calls) == 1
    assert ssh_calls[0].endswith(
        'motionile-target read -r tag release && /srv/motionile/bundle/scripts/deploy.sh "$tag" "$release"'
    )
    assert "owner-secret" not in result.stdout + result.stderr
    assert all("owner-secret" not in call and "private-key-material" not in call for call in sandbox.log)
    assert "private-key-material" not in result.stdout + result.stderr
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"released {COMMIT} to staging as {RELEASE}" in result.stdout


def test_the_release_ends_with_the_smoke_test_against_the_web_app(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox)

    smoke = [call for call in sandbox.log if call.startswith("pnpm --filter @motionile/tests run smoke")]
    assert result.returncode == 0, result.stdout + result.stderr
    assert smoke == ["pnpm --filter @motionile/tests run smoke WEB_BASE_URL=https://example.com CI=true"]
    assert "pnpm install --frozen-lockfile --filter @motionile/tests... WEB_BASE_URL= CI=true" in sandbox.log
    assert any(call.startswith("npm install --global") and "pnpm@" in call for call in sandbox.log)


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
    assert f"CidrIp={BUILD_IP}/32,Description=codebuild-42" in authorized[0]
    assert len(revoked) == 1
    assert f"CidrIp={BUILD_IP}/32" in revoked[0]
    deploy_index = next(index for index, call in enumerate(sandbox.log) if "deploy.sh" in call)
    revoke_index = sandbox.log.index(revoked[0])
    health_index = next(index for index, call in enumerate(sandbox.log) if "/health/" in call)
    assert deploy_index < revoke_index < health_index
    assert not (sandbox.stub_dir / "work" / "ssh").exists()


@pytest.mark.parametrize(
    "failure", ["FAIL_SSH", "FAIL_RSYNC", "FAIL_DEPLOY", "FAIL_AUTHORIZE", "FAIL_HEALTH", "FAIL_SMOKE"]
)
def test_the_release_always_revokes_port_22_and_deletes_the_key(sandbox: Sandbox, failure: str) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {failure: "1"})

    assert result.returncode != 0
    assert len(ingress_calls(sandbox, "revoke")) == 1
    assert f"CidrIp={BUILD_IP}/32" in ingress_calls(sandbox, "revoke")[0]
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


def test_the_first_release_pins_the_host_key_from_the_console_output(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, known_hosts=False)

    run_release(sandbox)

    name = "/motionile-deploy/staging/DEPLOY_SSH_KNOWN_HOSTS"
    assert sandbox.value(name) == f"{DEPLOY_HOST} {HOST_KEY}"
    assert sandbox.type_of(name) == "SecureString"
    assert sandbox.key_of(name) == "alias/motionile-staging-deploy-parameters"
    assert any(call.startswith("ec2 get-console-output") and "--latest" in call for call in sandbox.log)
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
    assert "delete it so the next release pins the key again" in result.stderr
    assert not (sandbox.stub_dir / "ssh-stdin").exists()


def test_the_release_builds_missing_images_with_hf_token_only_as_a_buildkit_secret(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    result = run_release(sandbox, {"STUB_IMAGES_EXIST": ""})

    builds = [call for call in sandbox.log if call.startswith("buildx build ")]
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
        assert f"--cache-from type=registry,ref={REGISTRY}/staging/buildcache:" in build
        assert "image-manifest=true,oci-mediatypes=true" in build
    assert (sandbox.stub_dir / "secret-seen").read_text(encoding="utf-8") == HUGGING_FACE_VALUE
    assert HUGGING_FACE_VALUE not in result.stdout + result.stderr
    assert all(HUGGING_FACE_VALUE not in call for call in sandbox.log)
    assert not (sandbox.stub_dir / "work" / "hf-token").exists()
    assert f"push --quiet {REGISTRY}/staging/motionile-api:{COMMIT}" in sandbox.log
    assert f"push --quiet {REGISTRY}/staging/motionile-worker:{COMMIT}" in sandbox.log


def test_the_release_never_rebuilds_an_existing_tag(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox)

    run_release(sandbox)

    assert not any(call.startswith(("buildx build", "push ")) for call in sandbox.log)


def test_a_production_release_uploads_both_sboms(sandbox: Sandbox) -> None:
    seed_release_parameters(sandbox, environment="production")
    bucket = "motionile-production-123456789012-release-artifacts"
    (sandbox.s3 / bucket).mkdir()
    docker = sandbox.stub_dir / "bin" / "docker"
    write_stub(
        docker,
        DOCKER_STUB.replace(
            "esac\nexit 0",
            '  run)\n    for argument in "$@"; do\n      case "$argument" in /sbom/*) '
            'name="${argument#/sbom/}" ;; *:/sbom) directory="${argument%:/sbom}" ;; esac\n    done\n'
            '    [[ -n "${name:-}" ]] && printf \'{"bomFormat":"CycloneDX","components":[{}]}\' > "$directory/$name"\n'
            "    ;;\nesac\nexit 0",
        ),
    )

    run_release(sandbox, {**release_env(sandbox, "production"), "ARTIFACT_BUCKET": bucket})

    for image in ("motionile-api", "motionile-worker"):
        assert (sandbox.s3 / bucket / "sbom" / RELEASE / f"{image}-{RELEASE}.cdx.json").exists()


def workflow_step(workflow: str, name: str) -> str:
    document = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    for job in document["jobs"].values():
        for step in job.get("steps", []):
            if step.get("name") == name:
                return str(step["run"])
    raise AssertionError(name)


def test_the_parity_check_and_the_trivy_scan_match_deploy_staging() -> None:
    release = RELEASE_SCRIPT.read_text(encoding="utf-8")
    parity = workflow_step("deploy-staging.yml", "Check the prompt-injection model passed its parity gate")
    scan = workflow_step("deploy-staging.yml", "Scan with Trivy")

    snippet = re.search(r"-c '(.+)'$", parity.strip())
    assert snippet is not None
    assert f"readonly PROMPT_GUARD_PARITY_CHECK='{snippet.group(1)}'" in release
    assert 'docker run --rm --entrypoint python "$1" -c "$PROMPT_GUARD_PARITY_CHECK"' in release
    trivy_image = re.search(r"aquasec/trivy:[0-9.]+", scan)
    assert trivy_image is not None
    assert f'readonly TRIVY_IMAGE="{trivy_image.group(0)}"' in release
    assert scan.split(trivy_image.group(0))[1].replace('"$IMAGE_REFERENCE"', '"$1"').strip() in " ".join(
        release.split()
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


def test_the_release_checks_the_host_key_strictly() -> None:
    release = RELEASE_SCRIPT.read_text(encoding="utf-8")

    assert "StrictHostKeyChecking yes" in release
    assert "GlobalKnownHostsFile /dev/null" in release
    assert "trap on_exit EXIT" in release


@pytest.mark.parametrize("path", BUILDSPECS, ids=lambda path: path.name)
def test_the_buildspecs_only_call_checked_scripts(path: Path) -> None:
    buildspec = yaml.safe_load(path.read_text(encoding="utf-8"))

    assert buildspec["version"] == 0.2
    assert buildspec["env"]["shell"] == "bash"
    assert "secrets-manager" not in buildspec["env"]
    assert "parameter-store" not in buildspec["env"]
    commands = [
        command
        for phase in buildspec["phases"].values()
        for block in ("commands", "finally")
        for command in phase.get(block, [])
    ]
    assert commands
    for command in commands:
        match = re.fullmatch(r"bash ((?:deploy|infra)/scripts/[a-z-]+\.sh)( [a-z/]+)?", command)
        assert match is not None, command
        script = REPOSITORY_ROOT / match.group(1)
        assert script.is_file(), command
        assert script.stat().st_mode & stat.S_IXUSR, command


def test_the_release_buildspec_cleans_up_in_a_finally_block() -> None:
    buildspec = yaml.safe_load(BUILDSPECS[1].read_text(encoding="utf-8"))

    assert buildspec["phases"]["build"]["finally"] == ["bash deploy/scripts/codebuild-release.sh cleanup"]


def ssh_keygen_available() -> bool:
    return shutil.which("ssh-keygen") is not None


def run_generate_keys(sandbox: Sandbox, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return sandbox.run(sandbox.root / "infra" / "scripts" / "generate-keys.sh", "production", extra_env=extra_env)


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


def test_generate_keys_uses_the_deploy_key_for_the_ssh_key_only_once_it_exists(sandbox: Sandbox) -> None:
    result = run_generate_keys(sandbox, {"STUB_DEPLOY_KEY": "1"})

    assert result.returncode == 0, result.stderr
    assert (
        sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY")
        == "alias/motionile-production-deploy-parameters"
    )
    assert sandbox.key_of("/motionile/production/CLOUDFRONT_PRIVATE_KEY") == "alias/aws/ssm"


def test_generate_keys_without_the_deploy_key_uses_the_default_ssm_key(sandbox: Sandbox) -> None:
    result = run_generate_keys(sandbox)

    assert result.returncode == 0, result.stderr
    assert sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY") == "alias/aws/ssm"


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


def run_infra(sandbox: Sandbox, stack: str, action: str, **extra: str) -> subprocess.CompletedProcess[str]:
    return sandbox.run(
        sandbox.root / "infra" / "scripts" / "codebuild-infra.sh",
        extra_env={"STACK": stack, "ACTION": action, "STATE_BUCKET": STATE_BUCKET, **extra},
    )


def tofu_calls(sandbox: Sandbox) -> list[str]:
    return [call for call in sandbox.log if call.startswith("tofu ")]


def test_an_environment_without_its_tfvars_fails_before_opentofu_runs(sandbox: Sandbox) -> None:
    (sandbox.s3 / STATE_BUCKET).mkdir()

    result = run_infra(sandbox, "production", "plan")

    assert result.returncode != 0
    assert f"s3://{STATE_BUCKET}/config/production.tfvars is missing" in result.stderr
    assert tofu_calls(sandbox) == []


def write_tfvars(sandbox: Sandbox) -> None:
    config = sandbox.s3 / STATE_BUCKET / "config"
    config.mkdir(parents=True)
    (config / "production.tfvars").write_text('domain = "example.com"\n', encoding="utf-8")


def test_an_environment_plan_reads_the_tfvars_from_the_state_bucket_and_applies_nothing(sandbox: Sandbox) -> None:
    write_tfvars(sandbox)

    result = run_infra(sandbox, "production", "plan")

    calls = tofu_calls(sandbox)
    assert result.returncode == 0, result.stderr
    assert len(calls) == 2
    assert "init -input=false -lockfile=readonly" in calls[0]
    assert f"-backend-config=bucket={STATE_BUCKET}" in calls[0]
    assert re.search(r"plan -input=false -var-file=\S+/production\.tfvars -out=\S+/production\.tfplan", calls[1])
    assert not any(call.startswith("ssm put-parameter") for call in sandbox.log)


def test_an_environment_apply_applies_the_saved_plan_and_moves_deploy_secrets_to_the_deploy_key(
    sandbox: Sandbox,
) -> None:
    write_tfvars(sandbox)
    deploy_key = "alias/motionile-production-deploy-parameters"
    sandbox.put("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY", PRIVATE_KEY)
    sandbox.put("/motionile-deploy/production/DATABASE_MIGRATION_URL", MIGRATION_URL, key=deploy_key)
    sandbox.put("/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY", "ssh-ed25519 AAAA", parameter_type="String")

    result = run_infra(sandbox, "production", "apply", STUB_DEPLOY_KEY="1")

    calls = tofu_calls(sandbox)
    plan_file = re.search(r"-out=(\S+)", calls[1])
    assert result.returncode == 0, result.stderr
    assert plan_file is not None
    assert calls[2].startswith(f"tofu -chdir={sandbox.root}/infra/aws/envs/production apply -input=false")
    assert plan_file.group(1) in calls[2]
    assert sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY") == deploy_key
    assert sandbox.value("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY") == PRIVATE_KEY
    assert sandbox.type_of("/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY") == "String"
    puts = [call for call in sandbox.log if call.startswith("ssm put-parameter")]
    assert len(puts) == 1
    assert "DEPLOY_SSH_PRIVATE_KEY" in puts[0]
    assert f"--key-id {deploy_key}" in puts[0]
    assert "re-encrypted /motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY" in result.stdout
    assert "private-key-material" not in result.stdout + result.stderr
    assert "owner-secret" not in result.stdout + result.stderr


def test_a_failed_environment_apply_reencrypts_nothing(sandbox: Sandbox) -> None:
    write_tfvars(sandbox)
    sandbox.put("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY", PRIVATE_KEY)

    result = run_infra(sandbox, "production", "apply", STUB_DEPLOY_KEY="1", FAIL_APPLY="1")

    assert result.returncode != 0
    assert sandbox.key_of("/motionile-deploy/production/DEPLOY_SSH_PRIVATE_KEY") == "alias/aws/ssm"


def test_the_first_bootstrap_apply_starts_empty_and_saves_its_state_in_the_new_bucket(sandbox: Sandbox) -> None:
    result = run_infra(sandbox, "bootstrap", "apply", STUB_CREATE_BUCKET=STATE_BUCKET)

    calls = tofu_calls(sandbox)
    assert result.returncode == 0, result.stderr
    assert "init -input=false -lockfile=readonly state=absent" in calls[0]
    assert "-backend-config" not in calls[0]
    saved = sandbox.s3 / STATE_BUCKET / "bootstrap" / "terraform.tfstate"
    assert json.loads(saved.read_text(encoding="utf-8")) == {"serial": 1}


def test_a_bootstrap_run_starts_from_the_saved_state_and_saves_the_new_one(sandbox: Sandbox) -> None:
    saved = sandbox.s3 / STATE_BUCKET / "bootstrap" / "terraform.tfstate"
    saved.parent.mkdir(parents=True)
    saved.write_text('{"serial": 1}\n', encoding="utf-8")

    result = run_infra(sandbox, "bootstrap", "apply", STUB_STATE_SERIAL="2")

    assert result.returncode == 0, result.stderr
    assert all(call.endswith("state=present") for call in tofu_calls(sandbox))
    assert json.loads(saved.read_text(encoding="utf-8")) == {"serial": 2}


def test_a_bootstrap_plan_never_writes_the_saved_state(sandbox: Sandbox) -> None:
    saved = sandbox.s3 / STATE_BUCKET / "bootstrap" / "terraform.tfstate"
    saved.parent.mkdir(parents=True)
    saved.write_text('{"serial": 1}\n', encoding="utf-8")

    result = run_infra(sandbox, "bootstrap", "plan", STUB_STATE_SERIAL="2")

    assert result.returncode == 0, result.stderr
    assert not any(" apply " in call for call in tofu_calls(sandbox))
    assert json.loads(saved.read_text(encoding="utf-8")) == {"serial": 1}


def test_a_bootstrap_apply_that_cannot_save_its_state_prints_it_and_fails(sandbox: Sandbox) -> None:
    result = run_infra(sandbox, "bootstrap", "apply")

    assert result.returncode != 0
    assert '----- BEGIN BOOTSTRAP STATE -----\n{"serial": 1}' in result.stdout


@pytest.mark.parametrize(
    ("stack", "action", "message"),
    [("ops", "plan", "STACK must be"), ("production", "destroy", "ACTION must be"), ("bootstrap", "keys", "keys")],
)
def test_the_infra_script_refuses_unknown_stacks_and_actions(
    sandbox: Sandbox, stack: str, action: str, message: str
) -> None:
    result = run_infra(sandbox, stack, action)

    assert result.returncode != 0
    assert message in result.stderr
    assert tofu_calls(sandbox) == []


def test_the_infra_keys_action_runs_generate_keys_for_the_environment(sandbox: Sandbox) -> None:
    result = run_infra(sandbox, "production", "keys")

    assert result.returncode == 0, result.stderr
    assert sandbox.value("/motionile-deploy/production/DEPLOY_SSH_PUBLIC_KEY") is not None
    assert tofu_calls(sandbox) == []


def opentofu_pin() -> tuple[str, str]:
    script = INSTALL_OPENTOFU.read_text(encoding="utf-8")
    version = re.search(r'^readonly TOFU_VERSION="([0-9.]+)"$', script, re.MULTILINE)
    digest = re.search(r'^readonly TOFU_LINUX_AMD64_SHA256="([0-9a-f]{64})"$', script, re.MULTILINE)
    assert version is not None
    assert digest is not None
    return version.group(1), digest.group(1)


def test_the_opentofu_pin_matches_the_version_infra_aws_requires() -> None:
    version, _ = opentofu_pin()

    for root in ("bootstrap", "envs/staging", "envs/production"):
        versions = (REPOSITORY_ROOT / "infra" / "aws" / root / "versions.tf").read_text(encoding="utf-8")
        assert f'required_version = "~> {version}"' in versions, root


@pytest.mark.parametrize("tampered", ["archive", "sums"])
def test_install_opentofu_refuses_an_archive_that_does_not_match_the_pin(sandbox: Sandbox, tampered: str) -> None:
    version, digest = opentofu_pin()
    archive = sandbox.stub_dir / "downloads" / f"tofu_{version}_linux_amd64.zip"
    archive.write_bytes(b"not the release")
    listed = digest if tampered == "archive" else hashlib.sha256(b"not the release").hexdigest()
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

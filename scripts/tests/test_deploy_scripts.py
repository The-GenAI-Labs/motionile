import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPOSITORY_ROOT / "deploy"
PUT_PARAMETERS = REPOSITORY_ROOT / "infra" / "scripts" / "put-parameters.sh"
SET_REDIS_AUTH_TOKEN = REPOSITORY_ROOT / "infra" / "scripts" / "set-redis-auth-token.sh"
SERVER_DOCKERFILE = REPOSITORY_ROOT / "apps" / "server" / "Dockerfile"
ENVIRONMENT_MODULE = REPOSITORY_ROOT / "infra" / "aws" / "modules" / "environment" / "main.tf"
RDS_CA_BUNDLE_URL = "https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem"
RDS_CA_BUNDLE_PATH = "/etc/motionile/certs/rds-global-bundle.pem"
REGISTRY = "123456789012.dkr.ecr.ap-south-1.amazonaws.com"
MIGRATION_URL = "postgresql://owner:owner-secret@db.example/motionile?sslmode=verify-full"
WORKER_IMAGE = f"{REGISTRY}/staging/motionile-worker:0123456789abcdef0123456789abcdef01234567"

AWS_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_LOG"
case "$1 $2" in
  "ssm get-parameters-by-path") cat "$STUB_SSM_JSON" ;;
  "ssm put-parameter")
    for argument in "$@"; do
      case "$argument" in file://*) cp "${argument#file://}" "$(mktemp "$STUB_DIR/uploaded-XXXXXX")" ;; esac
    done
    ;;
  "ecr get-login-password") echo token ;;
  "ecs describe-task-definition") cat "$STUB_TASK_DEFINITION_JSON" ;;
  "ecs register-task-definition")
    for argument in "$@"; do
      case "$argument" in file://*) cp "${argument#file://}" "$STUB_DIR/registered.json" ;; esac
    done
    echo "arn:aws:ecs:ap-south-1:123456789012:task-definition/motionile-staging-render:8"
    ;;
  "ecs wait") [[ -n "${FAIL_ECS_WAIT:-}" ]] && exit 255 ;;
  "ecs describe-services")
    if [[ -n "${ECS_ROLLED_BACK:-}" ]]; then
      echo "arn:aws:ecs:ap-south-1:123456789012:task-definition/motionile-staging-render:7"
    else
      echo "arn:aws:ecs:ap-south-1:123456789012:task-definition/motionile-staging-render:8"
    fi
    ;;
  "ssm get-parameter") printf '%s\n' "${STUB_AUTH_TOKEN:-}" ;;
  "elasticache modify-replication-group")
    for argument in "$@"; do
      case "$argument" in file://*) cp "${argument#file://}" "$STUB_DIR/modify-request.json" ;; esac
    done
    echo modifying
    ;;
esac
exit 0
"""

DOCKER_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_LOG"
images=$(cat "$MOTIONILE_ROOT/state/images.env" 2>/dev/null || true)
if [[ "$*" == *" run --rm --no-deps migrate"* && -f "$MOTIONILE_ROOT/.env.migrate" ]]; then
  cp "$MOTIONILE_ROOT/.env.migrate" "$STUB_DIR/migrate-env"
  stat -c %a "$MOTIONILE_ROOT/.env.migrate" > "$STUB_DIR/migrate-env-mode"
fi
if [[ "$*" == *" up --detach --remove-orphans"* ]]; then
  cp "$MOTIONILE_ROOT/.env" "$STUB_DIR/up-env-$(date +%s%N)"
  [[ -f "$MOTIONILE_ROOT/.env.migrate" ]] && touch "$STUB_DIR/migrate-env-during-up"
fi
case "$*" in
  *" run --rm --no-deps -T worker-default python -m motionile.scripts.copy_redis_state "*)
    cat > "$STUB_DIR/copy-stdin"
    echo "auth.revoked: copied=2 present=1 expired=0 without_ttl=0 unsupported=0"
    echo "unexpected output line"
    [[ -n "${FAIL_COPY:-}" ]] && exit 1
    ;;
  *"motionile.scripts.database_roles apply"*)
    [[ -n "${FAIL_DATABASE_ROLES:-}" ]] && exit 1
    ;;
  *"motionile.scripts.seed_skills"*)
    [[ -n "${FAIL_SEED_SKILLS:-}" ]] && exit 1
    ;;
  *"motionile.scripts.seed_platform_specs"*)
    [[ -n "${FAIL_SEED_PLATFORM_SPECS:-}" ]] && exit 1
    ;;
  *"motionile.scripts.seed_brand_fonts"*)
    [[ -n "${FAIL_SEED_BRAND_FONTS:-}" ]] && exit 1
    ;;
  *"motionile.scripts.seed_runtime_assets"*)
    [[ -n "${FAIL_SEED_RUNTIME_ASSETS:-}" ]] && exit 1
    ;;
  *" run --rm --no-deps migrate"*)
    [[ -n "${FAIL_MIGRATE:-}" ]] && exit 1
    ;;
  *" up --detach --wait --wait-timeout "*" clamav")
    [[ -n "${FAIL_SCANNER:-}" ]] && exit 1
    if [[ -n "${FAIL_UP_TAG:-}" && "$images" == *":${FAIL_UP_TAG}'"* ]]; then exit 1; fi
    ;;
  *" up --detach"*)
    if [[ -n "${FAIL_UP_TAG:-}" && "$images" == *":${FAIL_UP_TAG}'"* ]]; then exit 1; fi
    ;;
  *" exec -T api python"*)
    if [[ -n "${FAIL_READY_TAG:-}" && "$images" == *":${FAIL_READY_TAG}'"* ]]; then exit 1; fi
    ;;
  "login "*)
    cat >/dev/null
    [[ -n "${FAIL_LOGIN:-}" ]] && exit 1
    ;;
  "pull"*)
    if [[ -n "${FAIL_PULL_TAG:-}" && "$*" == *":${FAIL_PULL_TAG}"* ]]; then exit 1; fi
    ;;
esac
exit 0
"""


@dataclass
class Server:
    root: Path
    stub_dir: Path
    env: dict[str, str]

    @property
    def log(self) -> list[str]:
        path = self.stub_dir / "calls.log"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def set_parameters(self, values: dict[str, str]) -> None:
        payload = {
            "Parameters": [
                {"Name": f"/motionile/staging/{name}", "Value": value, "Type": "SecureString"}
                for name, value in values.items()
            ]
        }
        (self.stub_dir / "ssm.json").write_text(json.dumps(payload), encoding="utf-8")

    def run(
        self,
        script: str,
        *arguments: str,
        extra_env: dict[str, str] | None = None,
        stdin_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if stdin_text is None and script == "deploy.sh":
            stdin_text = f"{MIGRATION_URL}\n"
        return subprocess.run(  # noqa: S603
            [str(self.root / "bundle" / "scripts" / script), *arguments],
            env={**self.env, **(extra_env or {})},
            input=stdin_text,
            capture_output=True,
            text=True,
            check=False,
        )


def required_values() -> dict[str, str]:
    lines = (DEPLOY_DIR / "parameters.csv").read_text(encoding="utf-8").splitlines()[1:]
    rows = [line.split(",") for line in lines]
    values = {row[0]: "value" for row in rows if row[2] == "yes" and row[1] != "deploy"}
    values["IMAGE_REPOSITORY_API"] = f"{REGISTRY}/staging/motionile-api"
    values["IMAGE_REPOSITORY_WORKER"] = f"{REGISTRY}/staging/motionile-worker"
    values["ECR_REGISTRY"] = REGISTRY
    values["DATABASE_URL"] = "postgresql://app:p=ss word@db.example/motionile?sslmode=require"
    values["ENCRYPTION_KEYS"] = '{"1":"a2V5"}'
    return values


def write_stub(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.fixture
def server(tmp_path: Path) -> Server:
    root = tmp_path / "srv"
    shutil.copytree(DEPLOY_DIR, root / "bundle")
    stub_dir = tmp_path / "stubs"
    stub_dir.mkdir()
    write_stub(stub_dir / "aws", AWS_STUB)
    write_stub(stub_dir / "docker", DOCKER_STUB)
    instance_env = tmp_path / "instance-environment"
    instance_env.write_text("MOTIONILE_ENVIRONMENT=staging\nAWS_REGION=ap-south-1\n", encoding="utf-8")
    env = {
        "PATH": f"{stub_dir}:{os.environ['PATH']}",
        "MOTIONILE_ROOT": str(root),
        "INSTANCE_ENVIRONMENT_FILE": str(instance_env),
        "STUB_LOG": str(stub_dir / "calls.log"),
        "STUB_SSM_JSON": str(stub_dir / "ssm.json"),
        "STUB_TASK_DEFINITION_JSON": str(stub_dir / "task-definition.json"),
        "STUB_DIR": str(stub_dir),
        "DEPLOY_READY_ATTEMPTS": "2",
        "DEPLOY_READY_DELAY_SECONDS": "0",
    }
    created = Server(root=root, stub_dir=stub_dir, env=env)
    created.set_parameters(required_values())
    return created


def test_render_env_writes_only_catalog_parameters_with_mode_600(server: Server) -> None:
    server.set_parameters({**required_values(), "UNLISTED": "x"})

    result = server.run("render-env.sh")

    env_file = server.root / ".env"
    content = env_file.read_text(encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    assert "DATABASE_URL='postgresql://app:p=ss word@db.example/motionile?sslmode=require'" in content
    assert 'ENCRYPTION_KEYS=\'{"1":"a2V5"}\'' in content
    assert "UNLISTED" not in content
    assert "p=ss word" not in result.stdout + result.stderr


def test_render_env_never_needs_nor_writes_the_owner_database_url(server: Server) -> None:
    result = server.run("render-env.sh")

    runtime = (server.root / ".env").read_text(encoding="utf-8")
    assert result.returncode == 0, result.stderr
    assert "DATABASE_MIGRATION_URL" not in runtime
    assert not (server.root / ".env.migrate").exists()


def test_render_env_refuses_an_owner_database_url_the_instance_role_can_read(server: Server) -> None:
    server.set_parameters({**required_values(), "DATABASE_MIGRATION_URL": MIGRATION_URL})

    result = server.run("render-env.sh")

    assert result.returncode == 1
    assert "DATABASE_MIGRATION_URL is deploy-only and must live under /motionile-deploy/staging" in result.stderr
    assert "owner-secret" not in result.stdout + result.stderr
    assert not (server.root / ".env").exists()


def deploy_only_names() -> list[str]:
    lines = (DEPLOY_DIR / "parameters.csv").read_text(encoding="utf-8").splitlines()[1:]
    return [line.split(",")[0] for line in lines if line.split(",")[1] == "deploy"]


def test_the_catalog_lists_the_codebuild_release_parameters_as_deploy_only() -> None:
    assert set(deploy_only_names()) == {
        "DATABASE_MIGRATION_URL",
        "HF_TOKEN",
        "DEPLOY_SSH_PRIVATE_KEY",
        "DEPLOY_SSH_PUBLIC_KEY",
        "DEPLOY_SSH_KNOWN_HOSTS",
        "CLOUDFRONT_PUBLIC_KEY_PEM",
    }


@pytest.mark.parametrize("name", deploy_only_names())
def test_render_env_refuses_every_deploy_only_parameter_under_the_instance_path(server: Server, name: str) -> None:
    server.set_parameters({**required_values(), name: "deploy-only-value"})

    result = server.run("render-env.sh")

    assert result.returncode == 1
    assert f"{name} is deploy-only and must live under /motionile-deploy/staging" in result.stderr
    assert "deploy-only-value" not in result.stdout + result.stderr
    assert not (server.root / ".env").exists()


def test_deploy_hands_the_owner_url_only_to_the_migrate_runs_and_deletes_it_afterwards(server: Server) -> None:
    result = server.run("deploy.sh", "abc123")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (server.stub_dir / "migrate-env").read_text(
        encoding="utf-8"
    ) == f"DATABASE_MIGRATION_URL='{MIGRATION_URL}'\n"
    assert (server.stub_dir / "migrate-env-mode").read_text(encoding="utf-8").strip() == "600"
    assert not (server.stub_dir / "migrate-env-during-up").exists()
    assert not (server.root / ".env.migrate").exists()
    assert "owner-secret" not in result.stdout + result.stderr
    assert "owner-secret" not in (server.root / ".env").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "stdin_text", ["", "\n", "mysql://owner:pw@db/motionile\n", "postgresql://owner:it's@db/motionile\n"]
)
def test_deploy_without_a_usable_owner_url_on_stdin_changes_nothing(server: Server, stdin_text: str) -> None:
    result = server.run("deploy.sh", "abc123", stdin_text=stdin_text)

    assert result.returncode == 1
    assert "DATABASE_MIGRATION_URL" in result.stdout
    assert server.log == []
    assert not (server.root / ".env.migrate").exists()
    assert not (server.root / "state" / "current-tag").exists()


def test_a_failed_deployment_deletes_the_owner_url_too(server: Server) -> None:
    result = server.run("deploy.sh", "abc123", extra_env={"FAIL_MIGRATE": "1"})

    assert result.returncode == 1
    assert not (server.root / ".env.migrate").exists()


def test_render_env_names_missing_required_parameters_and_keeps_old_file(server: Server) -> None:
    (server.root / ".env").write_text("OLD=1\n", encoding="utf-8")
    values = required_values()
    del values["REDIS_PASSWORD"]
    del values["TURNSTILE_SECRET_KEY"]
    server.set_parameters(values)

    result = server.run("render-env.sh")

    assert result.returncode == 1
    assert "REDIS_PASSWORD" in result.stderr
    assert "TURNSTILE_SECRET_KEY" in result.stderr
    assert (server.root / ".env").read_text(encoding="utf-8") == "OLD=1\n"


@pytest.mark.parametrize("bad_value", ["line\nbreak", "it's"])
def test_render_env_rejects_values_the_env_file_cannot_hold(server: Server, bad_value: str) -> None:
    server.set_parameters({**required_values(), "SECURITY_PAGINATION_SECRET": bad_value})

    result = server.run("render-env.sh")

    assert result.returncode == 1
    assert "SECURITY_PAGINATION_SECRET" in result.stderr
    assert not (server.root / ".env").exists()


def test_deploy_migrates_starts_and_records_tags(server: Server) -> None:
    first = server.run("deploy.sh", "abc123")
    second = server.run("deploy.sh", "def456")

    state = server.root / "state"
    assert first.returncode == 0, first.stdout + first.stderr
    assert second.returncode == 0, second.stdout + second.stderr
    assert (state / "current-tag").read_text(encoding="utf-8").strip() == "def456"
    assert (state / "previous-tag").read_text(encoding="utf-8").strip() == "abc123"
    assert f"MOTIONILE_API_IMAGE='{REGISTRY}/staging/motionile-api:def456'" in (state / "images.env").read_text(
        encoding="utf-8"
    )
    calls = server.log
    migrate_index = next(index for index, call in enumerate(calls) if "run --rm --no-deps migrate" in call)
    up_index = next(index for index, call in enumerate(calls) if "up --detach --remove-orphans --wait" in call)
    assert migrate_index < up_index
    assert "deployed def456" in (server.root / "logs" / "deploy.log").read_text(encoding="utf-8")


def test_deploy_syncs_system_skills_between_migrations_and_startup(server: Server) -> None:
    result = server.run("deploy.sh", "abc123")

    calls = server.log
    migrate_index = next(index for index, call in enumerate(calls) if call.endswith("run --rm --no-deps migrate"))
    skills_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_skills" in call)
    up_index = next(index for index, call in enumerate(calls) if "up --detach --remove-orphans --wait" in call)
    assert result.returncode == 0, result.stdout + result.stderr
    assert migrate_index < skills_index < up_index


def test_deploy_grants_the_runtime_database_role_after_migrations_and_before_any_seed(server: Server) -> None:
    result = server.run("deploy.sh", "abc123")

    calls = server.log
    migrate_index = next(index for index, call in enumerate(calls) if call.endswith("run --rm --no-deps migrate"))
    roles_index = next(index for index, call in enumerate(calls) if "motionile.scripts.database_roles apply" in call)
    prompts_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_prompts" in call)
    assert result.returncode == 0, result.stdout + result.stderr
    assert migrate_index < roles_index < prompts_index


def test_failed_database_role_grants_keep_the_running_services_and_their_environment(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0
    previous = (server.root / ".env").read_text(encoding="utf-8")
    server.set_parameters({**required_values(), "DATABASE_URL": "postgresql://new_app@db.example/motionile"})
    earlier = len(server.log)
    restarts = sum("--remove-orphans" in call for call in server.log)

    result = server.run("deploy.sh", "next", extra_env={"FAIL_DATABASE_ROLES": "1"})

    assert result.returncode == 1
    assert "failed while granting the runtime database role" in result.stdout
    assert "no service was restarted; they keep running good with the previous environment" in result.stdout
    assert "rolling back" not in result.stdout
    assert sum("--remove-orphans" in call for call in server.log) == restarts
    assert (server.root / ".env").read_text(encoding="utf-8") == previous
    assert ":good'" in (server.root / "state" / "images.env").read_text(encoding="utf-8")
    assert (server.root / "state" / "current-tag").read_text(encoding="utf-8").strip() == "good"
    assert not [call for call in server.log[earlier:] if "seed_prompts" in call]
    assert not (server.root / "state" / "previous.env").exists()


def test_a_health_check_failure_restarts_the_previous_tag_with_the_previous_environment(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0
    previous = (server.root / ".env").read_text(encoding="utf-8")
    server.set_parameters({**required_values(), "DATABASE_URL": "postgresql://new_app@db.example/motionile"})

    result = server.run("deploy.sh", "broken", extra_env={"FAIL_READY_TAG": "broken"})

    environments = sorted(server.stub_dir.glob("up-env-*"))
    assert result.returncode == 1
    assert "rollback to good succeeded" in result.stdout
    assert len(environments) == 3
    assert "new_app" in environments[-2].read_text(encoding="utf-8")
    assert environments[-1].read_text(encoding="utf-8") == previous
    assert (server.root / ".env").read_text(encoding="utf-8") == previous


def test_deploy_syncs_platform_specifications_after_skills_and_before_startup(server: Server) -> None:
    result = server.run("deploy.sh", "abc123")

    calls = server.log
    skills_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_skills" in call)
    specs_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_platform_specs" in call)
    up_index = next(index for index, call in enumerate(calls) if "up --detach --remove-orphans --wait" in call)
    assert result.returncode == 0, result.stdout + result.stderr
    assert skills_index < specs_index < up_index


def test_deploy_waits_for_the_scanner_before_starting_the_application(server: Server) -> None:
    result = server.run("deploy.sh", "abc123")

    calls = server.log
    scanner_index = next(
        index for index, call in enumerate(calls) if call.endswith("up --detach --wait --wait-timeout 900 clamav")
    )
    up_index = next(index for index, call in enumerate(calls) if "up --detach --remove-orphans --wait" in call)
    specs_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_platform_specs" in call)
    assert result.returncode == 0, result.stdout + result.stderr
    assert specs_index < scanner_index < up_index


def test_an_unhealthy_scanner_fails_the_deployment_and_keeps_the_previous_tag(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "next", extra_env={"FAIL_SCANNER": "1"})

    assert result.returncode == 1
    assert "failed health checks" in result.stdout
    assert "rolling back from next to good" in result.stdout
    assert sum("--remove-orphans" in call for call in server.log) == 1
    assert (server.root / "state" / "current-tag").read_text(encoding="utf-8").strip() == "good"


def test_deploy_syncs_brand_fonts_after_platform_specifications_and_before_startup(server: Server) -> None:
    result = server.run("deploy.sh", "abc123")

    calls = server.log
    specs_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_platform_specs" in call)
    fonts_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_brand_fonts" in call)
    up_index = next(index for index, call in enumerate(calls) if "up --detach --remove-orphans --wait" in call)
    assert result.returncode == 0, result.stdout + result.stderr
    assert specs_index < fonts_index < up_index


def test_failed_brand_font_sync_rolls_back_and_fails(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "next", extra_env={"FAIL_SEED_BRAND_FONTS": "1"})

    assert result.returncode == 1
    assert "failed while syncing brand fonts" in result.stdout
    assert "no service was restarted; they keep running good" in result.stdout
    assert (server.root / "state" / "current-tag").read_text(encoding="utf-8").strip() == "good"


def test_deploy_syncs_runtime_assets_after_brand_fonts_and_before_startup(server: Server) -> None:
    result = server.run("deploy.sh", "abc123")

    calls = server.log
    fonts_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_brand_fonts" in call)
    assets_index = next(index for index, call in enumerate(calls) if "motionile.scripts.seed_runtime_assets" in call)
    up_index = next(index for index, call in enumerate(calls) if "up --detach --remove-orphans --wait" in call)
    assert result.returncode == 0, result.stdout + result.stderr
    assert fonts_index < assets_index < up_index


def test_failed_runtime_asset_sync_rolls_back_and_fails(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "next", extra_env={"FAIL_SEED_RUNTIME_ASSETS": "1"})

    assert result.returncode == 1
    assert "failed while syncing runtime assets" in result.stdout
    assert "no service was restarted; they keep running good" in result.stdout
    assert (server.root / "state" / "current-tag").read_text(encoding="utf-8").strip() == "good"


def test_failed_platform_specification_sync_rolls_back_and_fails(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "next", extra_env={"FAIL_SEED_PLATFORM_SPECS": "1"})

    assert result.returncode == 1
    assert "failed while syncing platform specifications" in result.stdout
    assert "no service was restarted; they keep running good" in result.stdout
    assert (server.root / "state" / "current-tag").read_text(encoding="utf-8").strip() == "good"


def test_failed_skill_sync_rolls_back_and_fails(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "next", extra_env={"FAIL_SEED_SKILLS": "1"})

    assert result.returncode == 1
    assert "failed while syncing system skills" in result.stdout
    assert "no service was restarted; they keep running good" in result.stdout
    assert (server.root / "state" / "current-tag").read_text(encoding="utf-8").strip() == "good"


def test_failed_health_check_rolls_back_to_the_previous_tag(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "broken", extra_env={"FAIL_UP_TAG": "broken"})

    state = server.root / "state"
    assert result.returncode == 1
    assert "rolling back from broken to good" in result.stdout
    assert "rollback to good succeeded" in result.stdout
    assert (state / "current-tag").read_text(encoding="utf-8").strip() == "good"
    assert ":good'" in (state / "images.env").read_text(encoding="utf-8")


def test_unready_api_rolls_back_to_the_previous_tag(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "no-database", extra_env={"FAIL_READY_TAG": "no-database"})

    assert result.returncode == 1
    assert "api is not ready yet (attempt 2 of 2)" in result.stdout
    assert "rollback to good succeeded" in result.stdout
    assert (server.root / "state" / "current-tag").read_text(encoding="utf-8").strip() == "good"


def test_failed_migration_rolls_back_and_fails(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "next", extra_env={"FAIL_MIGRATE": "1"})

    assert result.returncode == 1
    assert "failed during migrations" in result.stdout
    assert "no service was restarted" in result.stdout
    assert sum("--remove-orphans" in call for call in server.log) == 1
    assert (server.root / "state" / "current-tag").read_text(encoding="utf-8").strip() == "good"


def test_unpullable_images_change_nothing(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0

    result = server.run("deploy.sh", "missing", extra_env={"FAIL_PULL_TAG": "missing"})

    assert result.returncode == 1
    assert ":good'" in (server.root / "state" / "images.env").read_text(encoding="utf-8")
    assert not any("missing" in call and "up --detach" in call for call in server.log)


@pytest.mark.parametrize("tag", ["", "-rf", "a b", "x" * 200, "../etc"])
def test_deploy_rejects_invalid_tags(server: Server, tag: str) -> None:
    result = server.run("deploy.sh", tag)

    assert result.returncode != 0
    assert not (server.root / "state" / "current-tag").exists()


def test_concurrent_deployments_are_refused(server: Server) -> None:
    state = server.root / "state"
    state.mkdir(parents=True)
    lock = state / "deploy.lock"
    with subprocess.Popen(["flock", str(lock), "sleep", "5"]) as holder:  # noqa: S603, S607
        try:
            subprocess.run(["sleep", "0.3"], check=True)  # noqa: S607
            result = server.run("deploy.sh", "abc123")
        finally:
            holder.terminate()

    assert result.returncode == 1
    assert "another deployment holds" in result.stdout


def test_put_parameters_accepts_only_owner_parameters_and_hides_values(server: Server, tmp_path: Path) -> None:
    values_file = tmp_path / "staging.env"
    values_file.write_text("REDIS_PASSWORD=sup3r=secret\n\nTURNSTILE_SECRET_KEY=turnstile-value\n", encoding="utf-8")

    result = subprocess.run(  # noqa: S603
        [str(PUT_PARAMETERS), "staging", str(values_file)],
        env=server.env,
        capture_output=True,
        text=True,
        check=False,
    )

    calls = "\n".join(server.log)
    uploaded = sorted(path.read_text(encoding="utf-8") for path in server.stub_dir.glob("uploaded-*"))
    assert result.returncode == 0, result.stderr
    assert "--name /motionile/staging/REDIS_PASSWORD" in calls
    assert "--type SecureString" in calls
    assert "sup3r=secret" not in calls + result.stdout + result.stderr
    assert uploaded == ["sup3r=secret", "turnstile-value"]
    assert "--key-id" not in calls
    assert "DATABASE_URL" in result.stdout


def test_put_parameters_stores_the_owner_database_url_where_only_the_deploy_role_reads_it(
    server: Server, tmp_path: Path
) -> None:
    values_file = tmp_path / "staging.env"
    values_file.write_text(f"DATABASE_MIGRATION_URL={MIGRATION_URL}\n", encoding="utf-8")

    result = subprocess.run(  # noqa: S603
        [str(PUT_PARAMETERS), "staging", str(values_file)],
        env=server.env,
        capture_output=True,
        text=True,
        check=False,
    )

    calls = "\n".join(server.log)
    assert result.returncode == 0, result.stderr
    assert "--name /motionile-deploy/staging/DATABASE_MIGRATION_URL" in calls
    assert "--name /motionile/staging/DATABASE_MIGRATION_URL" not in calls
    assert "--key-id alias/motionile-staging-deploy-parameters" in calls
    assert "owner-secret" not in calls + result.stdout + result.stderr


def test_put_parameters_rejects_infrastructure_parameters(server: Server, tmp_path: Path) -> None:
    values_file = tmp_path / "staging.env"
    values_file.write_text("STORAGE_BUCKET=override\n", encoding="utf-8")

    result = subprocess.run(  # noqa: S603
        [str(PUT_PARAMETERS), "staging", str(values_file)],
        env=server.env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert "not an owner parameter" in result.stderr
    assert not server.log


def test_deploy_exposes_the_release_version_and_restores_it_on_rollback(server: Server) -> None:
    assert server.run("deploy.sh", "a" * 40, "v1.2.0").returncode == 0
    images = server.root / "state" / "images.env"
    assert "RELEASE_VERSION='v1.2.0'" in images.read_text(encoding="utf-8")

    result = server.run("deploy.sh", "b" * 40, "v1.3.0", extra_env={"FAIL_UP_TAG": "b" * 40})

    assert result.returncode == 1
    assert "RELEASE_VERSION='v1.2.0'" in images.read_text(encoding="utf-8")
    assert (server.root / "state" / "current-release").read_text(encoding="utf-8").strip() == "v1.2.0"


def test_deploy_defaults_the_release_version_to_the_commit(server: Server) -> None:
    result = server.run("deploy.sh", "0123456789abcdef0123456789abcdef01234567")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "RELEASE_VERSION='sha-0123456789ab'" in (server.root / "state" / "images.env").read_text(encoding="utf-8")
    assert "deployed 0123456789abcdef0123456789abcdef01234567 as release sha-0123456789ab" in result.stdout


@pytest.mark.parametrize("release", ["-v1", "v1 2", "v1;rm", "x" * 65])
def test_deploy_rejects_invalid_release_versions(server: Server, release: str) -> None:
    result = server.run("deploy.sh", "abc123", release)

    assert result.returncode != 0
    assert not (server.root / "state" / "current-tag").exists()


def test_the_production_compose_file_hands_the_parameter_file_only_to_service_containers() -> None:
    production = yaml.safe_load((DEPLOY_DIR / "compose.prod.yml").read_text(encoding="utf-8"))
    services = production["services"]

    for name in ("api", "mcp", "worker-default", "worker-generation"):
        assert services[name]["env_file"] == [{"path": "../.env", "required": True}], name
        assert services[name]["environment"].get("APP_ROLE") is None, name
    assert services["migrate"]["env_file"] == [
        {"path": "../.env", "required": True},
        {"path": "../.env.migrate", "required": False},
    ]
    assert services["migrate"]["environment"]["APP_ROLE"] == "migrator"
    for name in ("worker-render", "proxy", "redis", "clamav"):
        assert "env_file" not in services[name], name


def test_only_the_migrate_service_can_see_the_owner_database_url() -> None:
    for file_name in ("compose.yml", "compose.prod.yml", "compose.dev.yml"):
        assert "DATABASE_MIGRATION_URL" not in (DEPLOY_DIR / file_name).read_text(encoding="utf-8"), file_name


def test_every_container_stops_within_its_grace_period() -> None:
    services = yaml.safe_load((DEPLOY_DIR / "compose.yml").read_text(encoding="utf-8"))["services"]
    graceful = {
        "worker-default": ("60s", "--shutdown-graceful-timeout=45"),
        "worker-generation": ("5m", "--shutdown-graceful-timeout=280"),
        "worker-render": ("10m", "--shutdown-graceful-timeout=570"),
    }

    assert services["clamav"]["stop_grace_period"] == "30s"
    for name in ("api", "mcp"):
        assert services[name]["stop_grace_period"] == "30s"
        command = services[name]["command"]
        assert command[command.index("--timeout-graceful-shutdown") + 1] == "20"
    for name, (grace, flag) in graceful.items():
        assert services[name]["stop_grace_period"] == grace
        assert flag in services[name]["command"]


def test_deploy_runs_the_compose_render_worker_while_ecs_does_not(server: Server) -> None:
    result = server.run("deploy.sh", "abc123")

    assert result.returncode == 0, result.stdout + result.stderr
    assert not any("worker-render=0" in call for call in server.log)


def test_deploy_scales_the_compose_render_worker_to_zero_while_ecs_runs_it(server: Server) -> None:
    server.set_parameters({**required_values(), "RENDER_ON_ECS": "true"})

    result = server.run("deploy.sh", "abc123")

    assert result.returncode == 0, result.stdout + result.stderr
    up_calls = [call for call in server.log if " up --detach --remove-orphans" in call]
    assert up_calls
    assert all(call.endswith("--scale worker-render=0") for call in up_calls)


def render_task_definition() -> dict[str, object]:
    return {
        "taskDefinitionArn": "arn:aws:ecs:ap-south-1:123456789012:task-definition/motionile-staging-render:7",
        "family": "motionile-staging-render",
        "revision": 7,
        "status": "ACTIVE",
        "taskRoleArn": "arn:aws:iam::123456789012:role/motionile-staging-render-task",
        "executionRoleArn": "arn:aws:iam::123456789012:role/motionile-staging-render-execution",
        "networkMode": "awsvpc",
        "requiresCompatibilities": ["EC2"],
        "memory": "6144",
        "placementConstraints": [],
        "registeredAt": "2026-11-01T00:00:00Z",
        "containerDefinitions": [
            {
                "name": "worker-render",
                "image": f"{REGISTRY}/staging/motionile-worker:old",
                "user": "10001:10001",
                "readonlyRootFilesystem": True,
                "stopTimeout": 600,
                "environment": [
                    {"name": "APP_ROLE", "value": "render_worker"},
                    {"name": "RELEASE_VERSION", "value": "sha-old"},
                ],
                "secrets": [{"name": "DATABASE_URL", "valueFrom": "arn:aws:ssm:ap-south-1:123456789012:parameter/x"}],
            }
        ],
    }


def write_task_definition(server: Server, definition: dict[str, object]) -> None:
    (server.stub_dir / "task-definition.json").write_text(json.dumps(definition), encoding="utf-8")


def run_render_rollout(server: Server, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return server.run(
        "deploy-render-ecs.sh",
        "motionile-staging-render",
        "motionile-staging-render",
        "motionile-staging-render",
        WORKER_IMAGE,
        "sha-0123456789ab",
        extra_env=extra_env,
    )


def test_render_rollout_registers_the_new_image_and_release_and_keeps_everything_else(server: Server) -> None:
    write_task_definition(server, render_task_definition())

    result = run_render_rollout(server)

    assert result.returncode == 0, result.stdout + result.stderr
    registered = json.loads((server.stub_dir / "registered.json").read_text(encoding="utf-8"))
    container = registered["containerDefinitions"][0]
    assert container["image"] == WORKER_IMAGE
    assert {"name": "RELEASE_VERSION", "value": "sha-0123456789ab"} in container["environment"]
    assert {"name": "APP_ROLE", "value": "render_worker"} in container["environment"]
    assert container["secrets"] == render_task_definition()["containerDefinitions"][0]["secrets"]  # type: ignore[index]
    assert container["stopTimeout"] == 600
    assert registered["taskRoleArn"].endswith("render-task")
    assert "taskDefinitionArn" not in registered
    assert "revision" not in registered
    assert "placementConstraints" not in registered
    assert any("ecs update-service" in call and "motionile-staging-render:8" in call for call in server.log)
    assert any(call.startswith("ecs wait services-stable") for call in server.log)


def test_render_rollout_refuses_a_privileged_container(server: Server) -> None:
    definition = render_task_definition()
    definition["containerDefinitions"][0]["privileged"] = True  # type: ignore[index]
    write_task_definition(server, definition)

    result = run_render_rollout(server)

    assert result.returncode != 0
    assert "privileged" in result.stderr
    assert not any("register-task-definition" in call for call in server.log)


def test_render_rollout_fails_when_the_circuit_breaker_rolled_back(server: Server) -> None:
    write_task_definition(server, render_task_definition())

    result = run_render_rollout(server, {"ECS_ROLLED_BACK": "1"})

    assert result.returncode != 0
    assert "rolled back" in result.stderr


def test_render_rollout_fails_when_the_service_never_stabilizes(server: Server) -> None:
    write_task_definition(server, render_task_definition())

    result = run_render_rollout(server, {"FAIL_ECS_WAIT": "1"})

    assert result.returncode != 0
    assert "did not become stable" in result.stderr


@pytest.mark.parametrize("image", ["motionile-worker", f"{REGISTRY}/staging/motionile-worker:bad tag", "x;rm:tag"])
def test_render_rollout_rejects_invalid_images(server: Server, image: str) -> None:
    write_task_definition(server, render_task_definition())

    result = server.run("deploy-render-ecs.sh", "c", "s", "f", image, "sha-1")

    assert result.returncode != 0
    assert not any(call.startswith("ecs ") for call in server.log)


@pytest.mark.parametrize("strategy", ["rotate", "set"])
def test_set_redis_auth_token_keeps_the_token_off_the_command_line(server: Server, strategy: str) -> None:
    token = "Tk-" + "z" * 29
    result = subprocess.run(  # noqa: S603
        [str(SET_REDIS_AUTH_TOKEN), "staging", "motionile-staging-cache", strategy],
        env={**server.env, "STUB_AUTH_TOKEN": token},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    request = json.loads((server.stub_dir / "modify-request.json").read_text(encoding="utf-8"))
    assert request == {
        "ReplicationGroupId": "motionile-staging-cache",
        "AuthToken": token,
        "AuthTokenUpdateStrategy": strategy.upper(),
        "ApplyImmediately": True,
    }
    assert all(token not in call for call in server.log)
    assert token not in result.stdout + result.stderr
    assert any(call.startswith("elasticache wait replication-group-available") for call in server.log)


@pytest.mark.parametrize("token", ["", "too-short"])
def test_set_redis_auth_token_refuses_an_unusable_token(server: Server, token: str) -> None:
    result = subprocess.run(  # noqa: S603
        [str(SET_REDIS_AUTH_TOKEN), "staging", "motionile-staging-cache", "rotate"],
        env={**server.env, "STUB_AUTH_TOKEN": token},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert not any("modify-replication-group" in call for call in server.log)


def test_the_production_compose_file_switches_redis_and_the_caddyfile_through_parameters() -> None:
    production = yaml.safe_load((DEPLOY_DIR / "compose.prod.yml").read_text(encoding="utf-8"))
    services = production["services"]

    render_environment = services["worker-render"]["environment"]
    compose_redis_url = "redis://:${REDIS_PASSWORD:?set REDIS_PASSWORD}@redis:6379/0"
    assert render_environment["REDIS_URL"] == f"${{REDIS_URL:-{compose_redis_url}}}"
    for name, default in (("REDIS_AUTH_TOKEN", ""), ("REDIS_REQUIRE_TLS", "false")):
        assert render_environment[name] == f"${{{name}:-{default}}}"
    for name in ("api", "mcp", "worker-default", "worker-generation", "migrate"):
        assert services[name]["environment"]["REDIS_URL"] == render_environment["REDIS_URL"], name
    assert "./${PROXY_CADDYFILE:-Caddyfile}:/etc/caddy/Caddyfile:ro" in services["proxy"]["volumes"]
    assert (DEPLOY_DIR / "Caddyfile.edge").is_file()


def test_the_edge_caddyfile_listens_only_on_the_load_balancer_ports_and_rewrites_the_client_ip() -> None:
    caddyfile = (DEPLOY_DIR / "Caddyfile.edge").read_text(encoding="utf-8")

    assert "auto_https off" in caddyfile
    assert "trusted_proxies_strict" in caddyfile
    assert "header_up X-Forwarded-For {client_ip}" in caddyfile
    assert "http://:8080 {" in caddyfile
    assert "http://:8081 {" in caddyfile
    assert "{$API_DOMAIN}" not in caddyfile


COPY_TARGET = "rediss://master.motionile-staging-cache.abc123.aps1.cache.amazonaws.com:6379/0"
COPY_TOKEN = "Cp-" + "q" * 40


def write_redis_env_file(server: Server, extra: str = "") -> None:
    (server.root / ".env").write_text(f"REDIS_PASSWORD='compose-pass'\n{extra}", encoding="utf-8")


def test_copy_redis_state_reads_the_token_from_ssm_and_pipes_both_secrets_on_stdin(server: Server) -> None:
    write_redis_env_file(server)

    result = server.run("copy-redis-state.sh", "--target", COPY_TARGET, extra_env={"STUB_AUTH_TOKEN": COPY_TOKEN})

    assert result.returncode == 0, result.stdout + result.stderr
    assert (server.stub_dir / "copy-stdin").read_text(encoding="utf-8") == f"compose-pass\n{COPY_TOKEN}\n"
    copy_call = next(call for call in server.log if "motionile.scripts.copy_redis_state" in call)
    assert copy_call.endswith(
        f"run --rm --no-deps -T worker-default python -m motionile.scripts.copy_redis_state --target-url {COPY_TARGET}"
    )
    assert any(
        call.startswith("ssm get-parameter") and "/motionile/staging/REDIS_AUTH_TOKEN" in call for call in server.log
    )
    assert all(COPY_TOKEN not in call and "compose-pass" not in call for call in server.log)
    assert "auth.revoked: copied=2 present=1 expired=0 without_ttl=0 unsupported=0" in result.stdout
    assert "unexpected output line" not in result.stdout + result.stderr
    assert COPY_TOKEN not in result.stdout + result.stderr
    assert "compose-pass" not in result.stdout + result.stderr


def test_copy_redis_state_takes_the_token_from_stdin_and_passes_the_ca_bundle(server: Server) -> None:
    write_redis_env_file(server, "REDIS_CA_CERT_PATH='/certs/ca.pem'\n")

    result = server.run(
        "copy-redis-state.sh", "--target", COPY_TARGET, "--token-file", "-", stdin_text=COPY_TOKEN + "\n"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert (server.stub_dir / "copy-stdin").read_text(encoding="utf-8") == f"compose-pass\n{COPY_TOKEN}\n"
    assert not any(call.startswith("ssm ") for call in server.log)
    copy_call = next(call for call in server.log if "motionile.scripts.copy_redis_state" in call)
    assert copy_call.endswith("--ca-file /certs/ca.pem")


def test_copy_redis_state_takes_the_token_from_a_file(server: Server, tmp_path: Path) -> None:
    write_redis_env_file(server)
    token_file = tmp_path / "token"
    token_file.write_text(COPY_TOKEN, encoding="utf-8")

    result = server.run("copy-redis-state.sh", "--target", COPY_TARGET, "--token-file", str(token_file))

    assert result.returncode == 0, result.stdout + result.stderr
    assert (server.stub_dir / "copy-stdin").read_text(encoding="utf-8") == f"compose-pass\n{COPY_TOKEN}\n"


@pytest.mark.parametrize(
    "target",
    [
        "redis://master.cache.amazonaws.com:6379/0",
        f"rediss://:{COPY_TOKEN}@master.cache.amazonaws.com:6379/0",
        "rediss://master.cache.amazonaws.com/0",
        "rediss://master.cache.amazonaws.com:6379/0;id",
    ],
)
def test_copy_redis_state_refuses_targets_without_tls_or_with_credentials(server: Server, target: str) -> None:
    write_redis_env_file(server)

    result = server.run("copy-redis-state.sh", "--target", target, extra_env={"STUB_AUTH_TOKEN": COPY_TOKEN})

    assert result.returncode != 0
    assert not any("copy_redis_state" in call for call in server.log)
    assert COPY_TOKEN not in result.stdout + result.stderr


@pytest.mark.parametrize("token", ["", "too-short"])
def test_copy_redis_state_refuses_an_unusable_token(server: Server, token: str) -> None:
    write_redis_env_file(server)

    result = server.run("copy-redis-state.sh", "--target", COPY_TARGET, extra_env={"STUB_AUTH_TOKEN": token})

    assert result.returncode != 0
    assert not any("copy_redis_state" in call for call in server.log)


def test_copy_redis_state_fails_when_the_copy_fails_and_still_reports_counts(server: Server) -> None:
    write_redis_env_file(server)

    result = server.run(
        "copy-redis-state.sh", "--target", COPY_TARGET, extra_env={"STUB_AUTH_TOKEN": COPY_TOKEN, "FAIL_COPY": "1"}
    )

    assert result.returncode != 0
    assert "auth.revoked: copied=2" in result.stdout
    assert "the copy failed" in result.stderr


def dockerfile_stages() -> dict[str, str]:
    stages = re.split(r"^FROM ", SERVER_DOCKERFILE.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return {stage.split()[2]: stage for stage in stages if " AS " in stage.splitlines()[0]}


def test_both_images_take_the_rds_bundle_from_one_build_stage_pinned_to_aws_by_sha256() -> None:
    stages = dockerfile_stages()
    fetch = stages["rds-ca"]
    pins = re.findall(r"^ARG RDS_CA_BUNDLE_SHA256=([0-9a-f]+)$", SERVER_DOCKERFILE.read_text(encoding="utf-8"), re.M)

    assert len(pins) == 1
    assert re.fullmatch(r"[0-9a-f]{64}", pins[0])
    assert f"ARG RDS_CA_BUNDLE_URL={RDS_CA_BUNDLE_URL}\n" in fetch
    assert "hashlib.sha256(data).hexdigest()" in fetch
    assert "digest == expected or sys.exit(" in fetch
    assert f"chmod 0444 {RDS_CA_BUNDLE_PATH}" in fetch
    for name in ("api", "worker"):
        assert f"COPY --from=rds-ca {RDS_CA_BUNDLE_PATH} {RDS_CA_BUNDLE_PATH}\n" in stages[name], name
    assert not (REPOSITORY_ROOT / "apps" / "server" / "certs").exists()


def test_opentofu_points_database_ca_cert_path_at_the_bundle_in_the_images() -> None:
    environment = ENVIRONMENT_MODULE.read_text(encoding="utf-8")

    assert f'rds_ca_bundle_path                = "{RDS_CA_BUNDLE_PATH}"' in environment
    assert "var.enable_rds ? { DATABASE_CA_CERT_PATH = local.rds_ca_bundle_path } : {}" in environment


def test_a_failure_between_rendering_and_the_first_migration_restores_the_environment(server: Server) -> None:
    assert server.run("deploy.sh", "good").returncode == 0
    previous = (server.root / ".env").read_text(encoding="utf-8")
    server.set_parameters({**required_values(), "DATABASE_URL": "postgresql://new_app@db.example/motionile"})

    result = server.run("deploy.sh", "next", extra_env={"FAIL_LOGIN": "1"})

    assert result.returncode != 0
    assert (server.root / ".env").read_text(encoding="utf-8") == previous
    assert not (server.root / "state" / "previous.env").exists()
    assert not (server.root / ".env.migrate").exists()


def test_a_failed_redeploy_of_the_same_tag_restarts_it_with_the_previous_environment(server: Server) -> None:
    assert server.run("deploy.sh", "same").returncode == 0
    previous = (server.root / ".env").read_text(encoding="utf-8")
    server.set_parameters({**required_values(), "DATABASE_URL": "postgresql://new_app@db.example/motionile"})

    result = server.run("deploy.sh", "same", extra_env={"FAIL_READY_TAG": "same"})

    environments = sorted(server.stub_dir.glob("up-env-*"))
    assert result.returncode == 1
    assert "restarting same with the previous environment" in result.stdout
    assert "new_app" in environments[-2].read_text(encoding="utf-8")
    assert environments[-1].read_text(encoding="utf-8") == previous
    assert (server.root / ".env").read_text(encoding="utf-8") == previous


def test_the_instance_role_explicitly_denies_the_deploy_and_other_environment_parameters() -> None:
    modules = REPOSITORY_ROOT / "infra" / "aws" / "modules"
    compute = (modules / "compute" / "main.tf").read_text(encoding="utf-8")
    environment = ENVIRONMENT_MODULE.read_text(encoding="utf-8")
    github = (modules / "iam-github" / "main.tf").read_text(encoding="utf-8")
    key = (modules / "deploy-parameter-key" / "main.tf").read_text(encoding="utf-8")

    assert 'sid    = "DenyOtherParameterNamespaces"' in compute
    assert 'effect = "Deny"' in compute
    assert '"ssm:GetParametersByPath"' in compute
    assert 'actions   = ["ssm:DescribeParameters"]' in compute
    assert '["/${var.project}-deploy"],' in environment
    assert '["/${var.project}-deploy", "/${var.project}"]' not in environment
    other_environment_paths = (
        "[for environment in setsubtract(local.known_environments, [var.environment]) : "
        '"/${var.project}/${environment}"]'
    )
    assert other_environment_paths in environment
    assert '!startswith(var.parameter_path, "${path}/")' in compute
    assert "denied_parameter_paths          = local.denied_parameter_paths" in environment
    assert "resources = [var.deploy_parameter_key]" in github
    assert '"kms:*"' not in key
    assert "identifiers = [var.deploy_role_arn]" in key

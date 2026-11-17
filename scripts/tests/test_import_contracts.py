import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SERVER_ROOT = REPOSITORY_ROOT / "apps" / "server"
FIXTURES = Path(__file__).parent / "fixtures" / "import_contracts"


def lint_imports(source_root: Path, cache_dir: Path) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("lint-imports")
    assert executable is not None
    inherited = {name: value for name, value in os.environ.items() if name not in {"FORCE_COLOR", "CLICOLOR_FORCE"}}
    environment = {**inherited, "PYTHONPATH": str(source_root), "NO_COLOR": "1", "TERM": "dumb"}
    return subprocess.run(  # noqa: S603
        [executable, "--config", str(SERVER_ROOT / "pyproject.toml"), "--cache-dir", str(cache_dir)],
        cwd=source_root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def test_contracts_pass_on_layered_fixture(tmp_path: Path) -> None:
    result = lint_imports(FIXTURES / "passing", tmp_path)

    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    ("fixture", "broken_contract"),
    [
        ("failing_core", "core imports nothing from modules, engine or mcp BROKEN"),
        ("failing_engine", "engine imports nothing from modules BROKEN"),
    ],
)
def test_contracts_fail_on_violating_fixture(tmp_path: Path, fixture: str, broken_contract: str) -> None:
    result = lint_imports(FIXTURES / fixture, tmp_path)

    assert result.returncode == 1
    assert broken_contract in result.stdout


def test_contracts_fail_when_credits_import_billing(tmp_path: Path) -> None:
    source_root = tmp_path / "tree"
    shutil.copytree(FIXTURES / "passing", source_root)
    (source_root / "motionile" / "modules" / "credits" / "service.py").write_text(
        "from motionile.modules.billing.service import PRICE\n\nBALANCE = PRICE\n", encoding="utf-8"
    )

    result = lint_imports(source_root, tmp_path / "cache")

    assert result.returncode == 1
    assert "credits imports nothing from billing BROKEN" in result.stdout


def test_contracts_fail_when_credits_import_publishing(tmp_path: Path) -> None:
    source_root = tmp_path / "tree"
    shutil.copytree(FIXTURES / "passing", source_root)
    (source_root / "motionile" / "modules" / "credits" / "service.py").write_text(
        "from motionile.modules.publishing import PLATFORMS\n\nKNOWN = PLATFORMS\n", encoding="utf-8"
    )
    (source_root / "motionile" / "modules" / "publishing" / "__init__.py").write_text(
        "PLATFORMS = ()\n", encoding="utf-8"
    )

    result = lint_imports(source_root, tmp_path / "cache")

    assert result.returncode == 1
    assert "credits imports nothing from publishing BROKEN" in result.stdout


@pytest.mark.parametrize(
    ("importer", "imported", "broken_contract"),
    [
        ("users", "safety", "users and voices import nothing from safety or brand BROKEN"),
        ("voices", "brand", "users and voices import nothing from safety or brand BROKEN"),
        ("media", "brand", "media imports nothing from brand BROKEN"),
        ("safety", "generation", "safety imports nothing from generation BROKEN"),
    ],
)
def test_contracts_fail_on_forbidden_phase_13_imports(
    tmp_path: Path, importer: str, imported: str, broken_contract: str
) -> None:
    source_root = tmp_path / "tree"
    shutil.copytree(FIXTURES / "passing", source_root)
    (source_root / "motionile" / "modules" / importer / "service.py").write_text(
        f"import motionile.modules.{imported}\n\nDEPENDENCY = motionile.modules.{imported}\n", encoding="utf-8"
    )

    result = lint_imports(source_root, tmp_path / "cache")

    assert result.returncode == 1
    assert broken_contract in result.stdout


@pytest.mark.parametrize("importer", ["media", "generation", "publishing"])
def test_contracts_fail_when_any_module_imports_studio(tmp_path: Path, importer: str) -> None:
    source_root = tmp_path / "tree"
    shutil.copytree(FIXTURES / "passing", source_root)
    (source_root / "motionile" / "modules" / importer / "service.py").write_text(
        "from motionile.modules.studio.service import PROJECTS\n\nUSED = PROJECTS\n", encoding="utf-8"
    )

    result = lint_imports(source_root, tmp_path / "cache")

    assert result.returncode == 1
    assert "no other module imports studio BROKEN" in result.stdout


def test_contracts_pass_on_real_code(tmp_path: Path) -> None:
    result = lint_imports(SERVER_ROOT / "src", tmp_path)

    assert result.returncode == 0, result.stdout

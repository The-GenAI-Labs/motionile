import hashlib
import json
import shutil
from pathlib import Path

import pytest
from tests.fakes.runtime_assets import RuntimeAssetWorld
from tests.fakes.storage import InMemoryStorage

from motionile.modules.runtime_assets import (
    RuntimeAssetSeeder,
    RuntimeAssetSeedError,
    load_seed_directory,
)
from motionile.scripts.seed_runtime_assets import DEFAULT_DIRECTORY

MAX_SEED_BYTES = 8 * 1024 * 1024
STARTER_SLUGS = {"device-phone", "device-laptop", "env-studio"}
ORIGINS = {"in-house", "Poly Haven"}
LICENCE_URLS = {"https://creativecommons.org/publicdomain/zero/1.0/", "https://polyhaven.com/license"}


@pytest.fixture(scope="module")
def seeds_directory() -> Path:
    return DEFAULT_DIRECTORY


def copy_seed(source: Path, target: Path, slug: str) -> Path:
    destination = target / slug
    shutil.copytree(source / slug, destination)
    return destination


def test_every_committed_seed_loads_and_validates(seeds_directory: Path) -> None:
    seeds = load_seed_directory(seeds_directory)
    kinds = {seed.fields.kind for seed in seeds}
    lotties = [seed for seed in seeds if seed.fields.kind == "lottie"]

    assert {seed.fields.slug for seed in seeds} >= STARTER_SLUGS
    assert kinds == {"lottie", "gltf", "texture", "environment"}
    assert 6 <= len(lotties) <= 10
    assert all(seed.fields.author == "Motionile" for seed in lotties)


def test_the_starter_set_is_cc0_without_attribution_and_small(seeds_directory: Path) -> None:
    total = sum(path.stat().st_size for path in seeds_directory.rglob("*") if path.is_file())

    assert total < MAX_SEED_BYTES
    for record_path in seeds_directory.glob("*/licence.json"):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        assert record["licence"] == "CC0-1.0", record_path
        assert record["licenceUrl"] in LICENCE_URLS
        assert record["attributionRequired"] is False
        assert record["origin"] in ORIGINS
        assert record["retrievedOn"]
        assert record["sourceUrl"].startswith("https://")
        assert "lottiefiles" not in json.dumps(record).lower()
        if record["origin"] == "Poly Haven":
            assert record["sources"]
            assert all(source["url"].startswith("https://dl.polyhaven.org/") for source in record["sources"])


def test_a_seed_whose_bytes_changed_is_refused(seeds_directory: Path, tmp_path: Path) -> None:
    folder = copy_seed(seeds_directory, tmp_path, "icon-check")
    (folder / "asset.json").write_bytes((folder / "asset.json").read_bytes() + b" ")

    with pytest.raises(RuntimeAssetSeedError) as caught:
        load_seed_directory(tmp_path)

    assert "sha256" in caught.value.problems[0]


def test_a_seed_with_an_expression_is_refused_even_with_a_matching_hash(seeds_directory: Path, tmp_path: Path) -> None:
    folder = copy_seed(seeds_directory, tmp_path, "icon-star")
    document = json.loads((folder / "asset.json").read_text(encoding="utf-8"))
    document["layers"][0]["ks"]["r"]["x"] = "time * 360"
    data = json.dumps(document).encode()
    (folder / "asset.json").write_bytes(data)
    record = json.loads((folder / "licence.json").read_text(encoding="utf-8"))
    record["sha256"] = hashlib.sha256(data).hexdigest()
    (folder / "licence.json").write_text(json.dumps(record), encoding="utf-8")

    with pytest.raises(RuntimeAssetSeedError) as caught:
        load_seed_directory(tmp_path)

    assert caught.value.problems == ["icon-star: Expressions are not allowed."]


def test_a_seed_in_the_wrong_folder_is_refused(seeds_directory: Path, tmp_path: Path) -> None:
    shutil.copytree(seeds_directory / "icon-heart", tmp_path / "icon-love")

    with pytest.raises(RuntimeAssetSeedError) as caught:
        load_seed_directory(tmp_path)

    assert "folder name" in caught.value.problems[0]


async def test_syncing_creates_enabled_rows_then_leaves_them_alone(seeds_directory: Path, tmp_path: Path) -> None:
    for slug in ("icon-check", "texture-grid", "shape-capsule"):
        copy_seed(seeds_directory, tmp_path, slug)
    seeds = load_seed_directory(tmp_path)
    world = RuntimeAssetWorld()
    storage = InMemoryStorage()
    seeder = RuntimeAssetSeeder(world.transaction, storage, store=world.store)

    first = await seeder.sync(seeds)
    world.by_slug("icon-check").enabled = False
    second = await seeder.sync(seeds)

    assert (first.created, first.updated, first.unchanged) == (3, 0, 0)
    assert (second.created, second.updated, second.unchanged) == (0, 0, 3)
    row = world.by_slug("texture-grid")
    assert row.enabled is True
    assert world.by_slug("icon-check").enabled is False
    assert storage.objects[row.storage_key].data == (tmp_path / "texture-grid" / "asset.png").read_bytes()
    assert row.preview_key is not None
    assert storage.objects[row.preview_key].content_type == "image/webp"
    assert row.metadata_["seed"]["origin"] == "in-house"
    assert row.created_by is None


async def test_syncing_updates_changed_records_and_bytes(seeds_directory: Path, tmp_path: Path) -> None:
    folder = copy_seed(seeds_directory, tmp_path, "icon-heart")
    world = RuntimeAssetWorld()
    storage = InMemoryStorage()
    seeder = RuntimeAssetSeeder(world.transaction, storage, store=world.store)
    await seeder.sync(load_seed_directory(tmp_path))
    record = json.loads((folder / "licence.json").read_text(encoding="utf-8"))
    document = json.loads((folder / "asset.json").read_text(encoding="utf-8"))
    document["op"] = 45
    data = json.dumps(document).encode()
    (folder / "asset.json").write_bytes(data)
    record |= {"sha256": hashlib.sha256(data).hexdigest(), "title": "Beating heart"}
    (folder / "licence.json").write_text(json.dumps(record), encoding="utf-8")

    report = await seeder.sync(load_seed_directory(tmp_path))

    row = world.by_slug("icon-heart")
    assert (report.created, report.updated) == (0, 1)
    assert row.title == "Beating heart"
    assert bytes(row.sha256) == hashlib.sha256(data).digest()
    assert row.size_bytes == len(data)
    assert storage.objects[row.storage_key].data == data
    assert row.metadata_["durationMs"] == 1500

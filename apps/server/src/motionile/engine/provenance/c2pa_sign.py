import asyncio
import contextlib
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Final, Protocol, cast

import c2pa  # type: ignore[reportMissingTypeStubs]
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from pydantic import JsonValue

from motionile.engine.provenance.manifest import Ingredient, ingredient_definition
from motionile.engine.provenance.trust import DEFAULT_MEMORY_THRESHOLD_MB, c2pa_settings, certificate_serial

P256_COORDINATE_BYTES: Final = 32
SIGNING_FAILED: Final = "signing_failed"
UNSUPPORTED_FORMAT: Final = "unsupported_format"


class SigningKey(Protocol):
    @property
    def certificate_chain(self) -> bytes: ...

    @property
    def tsa_url(self) -> str | None: ...

    def sign(self, data: bytes) -> bytes: ...


class IngredientSink(Protocol):
    def add_ingredient(self, ingredient_json: str, format: str, source: BinaryIO) -> None: ...  # noqa: A002


class ProvenanceError(Exception):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class IngredientFile:
    ingredient: Ingredient
    path: Path


@dataclass(frozen=True, slots=True)
class SignedAsset:
    path: Path
    manifest_sha256: bytes
    certificate_serial: str


def p1363_signature(der: bytes) -> bytes:
    r, s = decode_dss_signature(der)
    return r.to_bytes(P256_COORDINATE_BYTES, "big") + s.to_bytes(P256_COORDINATE_BYTES, "big")


class CallbackSigner:
    def __init__(self, key: SigningKey) -> None:
        self._key = key
        self.error: BaseException | None = None

    def __call__(self, data: bytes) -> bytes:
        try:
            return p1363_signature(self._key.sign(data))
        except Exception as error:
            self.error = error
            return b""


def manifest_format(manifest: Mapping[str, JsonValue]) -> str | None:
    value = manifest.get("format")
    return value if isinstance(value, str) else None


def remove_partial(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


def sign_file_sync(  # noqa: PLR0913
    src: Path,
    dst: Path,
    media_type: str,
    manifest: Mapping[str, JsonValue],
    key: SigningKey,
    *,
    ingredients: Sequence[IngredientFile] = (),
    memory_threshold_mb: int = DEFAULT_MEMORY_THRESHOLD_MB,
) -> SignedAsset:
    if manifest_format(manifest) != media_type:
        raise ProvenanceError(UNSUPPORTED_FORMAT, "The manifest describes a different format than the file.")
    callback = CallbackSigner(key)
    chain = key.certificate_chain
    settings = json.dumps(c2pa_settings(memory_threshold_mb=memory_threshold_mb))
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        with (
            c2pa.Context(c2pa.Settings.from_json(settings)) as context,
            c2pa.Signer.from_callback(
                callback, c2pa.C2paSigningAlg.ES256, chain.decode("ascii"), key.tsa_url
            ) as signer,
            c2pa.Builder(json.dumps(dict(manifest)), context) as builder,
        ):
            sink = cast(IngredientSink, builder)
            for item in ingredients:
                with item.path.open("rb") as source:
                    sink.add_ingredient(
                        json.dumps(ingredient_definition(item.ingredient)), item.ingredient.media_type, source
                    )
            with src.open("rb") as source, dst.open("w+b") as destination:
                manifest_bytes = builder.sign(signer, media_type, source, destination)
    except c2pa.C2paError as error:
        remove_partial(dst)
        if callback.error is not None:
            raise callback.error from None
        raise ProvenanceError(SIGNING_FAILED, f"Signing failed: {type(error).__name__}.") from None
    except BaseException:
        remove_partial(dst)
        raise
    if callback.error is not None:
        remove_partial(dst)
        raise callback.error
    return SignedAsset(dst, hashlib.sha256(manifest_bytes).digest(), certificate_serial(chain))


async def sign_file(  # noqa: PLR0913
    src: Path,
    dst: Path,
    media_type: str,
    manifest: Mapping[str, JsonValue],
    key: SigningKey,
    *,
    ingredients: Sequence[IngredientFile] = (),
    memory_threshold_mb: int = DEFAULT_MEMORY_THRESHOLD_MB,
) -> SignedAsset:
    return await asyncio.to_thread(
        sign_file_sync,
        src,
        dst,
        media_type,
        manifest,
        key,
        ingredients=ingredients,
        memory_threshold_mb=memory_threshold_mb,
    )

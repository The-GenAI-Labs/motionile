import asyncio
import json
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO, Final, cast

import c2pa  # type: ignore[reportMissingTypeStubs]

from motionile.engine.provenance.manifest import (
    ACTIONS_LABEL,
    CLAIM_GENERATOR,
    CREATED_ACTION,
    DISCLOSURE_LABEL,
    DigitalSourceType,
)
from motionile.engine.provenance.trust import TrustPolicy, c2pa_settings
from motionile.engine.provenance.types import AiDisclosure

VIDEO_TYPE: Final = "video/mp4"
TRUSTED_STATE: Final = "Trusted"
VALID_STATE: Final = "Valid"
UNTRUSTED_CREDENTIAL: Final = "signingCredential.untrusted"
REQUIRED_SUCCESS: Final = ("claimSignature.validated", "claimSignature.insideValidity")
BMFF_HASH_MATCH: Final = "assertion.bmffHash.match"
DATA_HASH_MATCH: Final = "assertion.dataHash.match"
TIMESTAMP_VALIDATED: Final = "timeStamp.validated"
BOX_HEADER_BYTES: Final = 8
LARGE_SIZE_BYTES: Final = 8
MAX_TOP_LEVEL_BOXES: Final = 64


class TrustLevel(StrEnum):
    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"


@dataclass(frozen=True, slots=True)
class Expectation:
    source_type: DigitalSourceType
    ingredient_count: int = 0
    disclosure: AiDisclosure | None = None


@dataclass(frozen=True, slots=True)
class VerificationResult:
    trust: TrustLevel | None
    state: str | None
    problems: tuple[str, ...]
    certificate_serial: str | None = None

    @property
    def ok(self) -> bool:
        return not self.problems and self.trust is not None


def mapping(value: object) -> Mapping[str, object]:
    return cast(Mapping[str, object], value) if isinstance(value, dict) else {}


def items(value: object) -> Sequence[object]:
    return cast(Sequence[object], value) if isinstance(value, list) else ()


def codes(entries: object) -> set[str]:
    found: set[str] = set()
    for entry in items(entries):
        code = mapping(entry).get("code")
        if isinstance(code, str):
            found.add(code)
    return found


def hash_code(media_type: str) -> str:
    return BMFF_HASH_MATCH if media_type == VIDEO_TYPE else DATA_HASH_MATCH


def first_action(assertions: Sequence[object]) -> Mapping[str, object]:
    for assertion in assertions:
        entry = mapping(assertion)
        if entry.get("label") == ACTIONS_LABEL:
            actions = items(mapping(entry.get("data")).get("actions"))
            return mapping(actions[0]) if actions else {}
    return {}


def disclosure_value(assertions: Sequence[object]) -> object:
    for assertion in assertions:
        entry = mapping(assertion)
        if entry.get("label") == DISCLOSURE_LABEL:
            return mapping(entry.get("data")).get("aiDisclosure")
    return None


def generator_name(manifest: Mapping[str, object]) -> object:
    generators = items(manifest.get("claim_generator_info"))
    return mapping(generators[0]).get("name") if generators else None


def status_problems(state: str | None, results: Mapping[str, object], media_type: str, trust: TrustPolicy) -> list[str]:
    problems: list[str] = []
    failures = codes(results.get("failure"))
    successes = codes(results.get("success"))
    tolerated: set[str] = set() if trust.require_trusted else {UNTRUSTED_CREDENTIAL}
    allowed_states = {TRUSTED_STATE} if trust.require_trusted else {TRUSTED_STATE, VALID_STATE}
    if state not in allowed_states:
        problems.append(f"state_{(state or 'missing').lower()}")
    problems.extend(f"failure:{code}" for code in sorted(failures - tolerated))
    required = [*REQUIRED_SUCCESS, hash_code(media_type)]
    if trust.require_timestamp:
        required.append(TIMESTAMP_VALIDATED)
    problems.extend(f"missing:{code}" for code in required if code not in successes)
    return problems


def manifest_problems(manifest: Mapping[str, object], expected: Expectation) -> list[str]:
    problems: list[str] = []
    assertions = items(manifest.get("assertions"))
    created = first_action(assertions)
    if created.get("action") != CREATED_ACTION:
        problems.append("created_action_missing")
    elif created.get("digitalSourceType") != expected.source_type.value:
        problems.append("source_type_mismatch")
    if generator_name(manifest) != CLAIM_GENERATOR:
        problems.append("claim_generator_mismatch")
    if len(items(manifest.get("ingredients"))) != expected.ingredient_count:
        problems.append("ingredient_count_mismatch")
    wanted = expected.disclosure.value if expected.disclosure is not None else None
    if disclosure_value(assertions) != wanted:
        problems.append("disclosure_mismatch")
    return problems


def evaluate(store_json: str, media_type: str, trust: TrustPolicy, expected: Expectation) -> VerificationResult:
    store = mapping(json.loads(store_json))
    state = store.get("validation_state")
    state_name = state if isinstance(state, str) else None
    active = store.get("active_manifest")
    manifests = mapping(store.get("manifests"))
    manifest = mapping(manifests.get(active)) if isinstance(active, str) else mapping(None)
    if not manifest:
        return VerificationResult(None, state_name, ("manifest_missing",))
    results = mapping(mapping(store.get("validation_results")).get("activeManifest"))
    problems = [*status_problems(state_name, results, media_type, trust), *manifest_problems(manifest, expected)]
    serial = mapping(manifest.get("signature_info")).get("cert_serial_number")
    level = TrustLevel.TRUSTED if state_name == TRUSTED_STATE else TrustLevel.UNTRUSTED
    return VerificationResult(
        level if not problems else None,
        state_name,
        tuple(problems),
        serial if isinstance(serial, str) else None,
    )


def box_header(handle: BinaryIO, offset: int, end: int) -> tuple[str, int] | None:
    handle.seek(offset)
    header = handle.read(BOX_HEADER_BYTES)
    if len(header) < BOX_HEADER_BYTES:
        return None
    size, kind = struct.unpack(">I4s", header)
    if size == 1:
        large = handle.read(LARGE_SIZE_BYTES)
        if len(large) < LARGE_SIZE_BYTES:
            return None
        (size,) = struct.unpack(">Q", large)
    elif size == 0:
        size = end - offset
    if size < BOX_HEADER_BYTES:
        return None
    return kind.decode("latin-1"), size


def top_level_boxes(path: Path) -> list[str]:
    end = path.stat().st_size
    kinds: list[str] = []
    with path.open("rb") as handle:
        offset = 0
        while offset < end and len(kinds) < MAX_TOP_LEVEL_BOXES:
            header = box_header(handle, offset, end)
            if header is None:
                return []
            kind, size = header
            kinds.append(kind)
            offset += size
    return kinds


def moov_before_mdat(boxes: Sequence[str]) -> bool:
    return "moov" in boxes and "mdat" in boxes and boxes.index("moov") < boxes.index("mdat")


def verify_file_sync(path: Path, media_type: str, trust: TrustPolicy, expected: Expectation) -> VerificationResult:
    settings = json.dumps(c2pa_settings(trust))
    try:
        with (
            c2pa.Context(c2pa.Settings.from_json(settings)) as context,
            path.open("rb") as source,
            c2pa.Reader(media_type, source, context=context) as reader,
        ):
            store_json = reader.json()
    except c2pa.C2paError:
        return VerificationResult(None, None, ("manifest_missing",))
    result = evaluate(store_json, media_type, trust, expected)
    if media_type == VIDEO_TYPE and not moov_before_mdat(top_level_boxes(path)):
        return VerificationResult(None, result.state, (*result.problems, "moov_after_mdat"), result.certificate_serial)
    return result


async def verify_file(path: Path, media_type: str, trust: TrustPolicy, expected: Expectation) -> VerificationResult:
    return await asyncio.to_thread(verify_file_sync, path, media_type, trust, expected)

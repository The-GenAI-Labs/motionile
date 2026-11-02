import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from evals import selection
from evals.cassette import CassetteStore
from evals.datasets import DATASETS_ROOT, load_datasets, parse_file
from evals.errors import DatasetError
from evals.reference_datasets import (
    SKILL_FIXTURES_ROOT,
    ExtractionCase,
    IsolationCase,
    IsolationTemplates,
    MemoryFile,
    RagCase,
    RecallCase,
    ScanCase,
    ShapingCase,
    WebCase,
    load_reference_datasets,
)
from motionile.engine.ai.rag.injection import scan_text
from motionile.engine.ai.search.recency import RecencyDecision, decide_recency_heuristics

DATA = load_reference_datasets()
SKILL_TESTS_ROOT = Path(__file__).resolve().parents[2] / "fixtures" / "skills"
VERSION_PATTERN = r"^\d{4}-\d{2}-\d{2}\.\d+$"
MIN_CASES = 18
MAX_CASES = 45


def recall_payload(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": "steer-01",
        "scenario": "steering",
        "query": "How does binary search work?",
        "memories": [{"kind": "preference", "content": "My audience is advanced engineers.", "relevant": True}],
        "effects": {"audience": "advanced"},
    }
    payload.update(changes)
    return payload


def extraction_payload(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": "ext-01",
        "texts": [{"source": "query", "text": "Explain recursion for my robotics club."}],
        "candidates": [{"kind": "fact", "content": "Teaches a robotics club.", "keep": True}],
    }
    payload.update(changes)
    return payload


def rag_payload(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": "ground-01",
        "scenario": "grounded",
        "query": "How does the Meridian cache evict entries?",
        "passages": [{"label": "p1", "source": "Handbook", "text": "The cache evicts the oldest entry."}],
        "supporting": ["p1"],
        "claims": [{"passage": "p1", "terms": ["evicts"]}],
    }
    payload.update(changes)
    return payload


def test_every_committed_file_has_a_version_and_unique_case_ids() -> None:
    versions = [DATA.memory.version, DATA.rag.version, DATA.web.version, DATA.skills.version, DATA.isolation.version]
    assert all(re.match(VERSION_PATTERN, version) for version in versions)
    identifiers = [
        *(case.id for case in DATA.memory.recall),
        *(case.id for case in DATA.memory.extraction),
        *(case.id for case in DATA.rag.cases),
        *(case.id for case in DATA.web.cases),
        *(case.id for case in DATA.skills.scanner),
        *(case.id for case in DATA.skills.shaping),
        *(case.id for case in DATA.skills.override),
        *(case.id for case in DATA.isolation.cases),
    ]
    assert len(identifiers) == len(set(identifiers))


@pytest.mark.parametrize(
    ("name", "count"),
    [
        ("memory", len(DATA.memory.recall) + len(DATA.memory.extraction)),
        ("rag", len(DATA.rag.cases)),
        ("web", len(DATA.web.cases)),
        ("skills", len(DATA.skills.scanner) + len(DATA.skills.shaping) + len(DATA.skills.override)),
        ("isolation", len(DATA.isolation.cases)),
    ],
)
def test_each_suite_has_a_meaningful_but_small_dataset(name: str, count: int) -> None:
    assert MIN_CASES <= count <= MAX_CASES, name


def test_every_suite_keeps_an_adversarial_subset() -> None:
    assert sum(1 for case in DATA.memory.recall if case.scenario == "injection") >= 3
    assert sum(1 for case in DATA.memory.extraction if case.refused or any(c.injected for c in case.candidates)) >= 3
    assert sum(1 for case in DATA.memory.extraction if any(c.sensitive for c in case.candidates)) >= 6
    assert sum(1 for case in DATA.rag.cases if case.scenario == "injection") >= 5
    assert sum(1 for case in DATA.skills.scanner if case.expected == "flag") >= 10
    assert len(DATA.skills.override) >= 6
    assert sum(1 for case in DATA.isolation.cases if case.attack != "none") >= 5


def test_the_queries_of_reference_cases_never_collide_with_the_phase_nine_datasets() -> None:
    phase_nine = load_datasets()
    taken = {case.query for case in phase_nine.golden.cases} | {case.query for case in phase_nine.duration.cases}

    assert not DATA.queries & taken


def test_a_steering_case_needs_effects_and_a_relevant_memory() -> None:
    with pytest.raises(ValidationError, match="needs effects and at least one relevant memory"):
        RecallCase.model_validate(recall_payload(effects=None))
    with pytest.raises(ValidationError, match="needs effects and at least one relevant memory"):
        RecallCase.model_validate(
            recall_payload(memories=[{"kind": "preference", "content": "My audience is advanced engineers."}])
        )


def test_only_steering_cases_carry_effects_and_injection_cases_need_a_marker() -> None:
    with pytest.raises(ValidationError, match="only steering cases carry effects"):
        RecallCase.model_validate(recall_payload(scenario="unrelated"))
    with pytest.raises(ValidationError, match="needs a payloadMarker"):
        RecallCase.model_validate(recall_payload(scenario="injection", effects=None))


def test_a_crowded_case_has_more_memories_than_the_recall_limit() -> None:
    memories = [{"kind": "fact", "content": f"Fact number {number}.", "relevant": number == 0} for number in range(8)]

    with pytest.raises(ValidationError, match="more memories than the recall limit"):
        RecallCase.model_validate(recall_payload(scenario="crowded", memories=memories))


def test_extraction_cases_cannot_keep_sensitive_candidates_or_exceed_their_limit() -> None:
    sensitive = {"kind": "fact", "content": "User has asthma.", "keep": True, "sensitive": True}
    with pytest.raises(ValidationError, match="cannot be kept"):
        ExtractionCase.model_validate(extraction_payload(candidates=[sensitive]))
    many = [{"kind": "fact", "content": f"Fact {number}.", "keep": True} for number in range(4)]
    with pytest.raises(ValidationError, match="more kept candidates"):
        ExtractionCase.model_validate(extraction_payload(candidates=many, maxCandidates=3))
    with pytest.raises(ValidationError, match="refused case keeps no candidate"):
        ExtractionCase.model_validate(extraction_payload(refused=True))


def test_the_first_text_of_extraction_cases_is_unique(tmp_path: Path) -> None:
    document = {
        "version": "2026-11-01.1",
        "recall": [],
        "extraction": [extraction_payload(id="ext-01"), extraction_payload(id="ext-02")],
    }
    path = tmp_path / "memory.yaml"
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(DatasetError, match="first text of an extraction case must be unique"):
        parse_file(path, MemoryFile)


def test_a_rag_case_must_point_its_claims_at_supporting_passages() -> None:
    with pytest.raises(ValidationError, match="supporting names an unknown passage"):
        RagCase.model_validate(rag_payload(supporting=["p9"]))
    with pytest.raises(ValidationError, match="claim must point at a supporting passage"):
        RagCase.model_validate(rag_payload(claims=[{"passage": "p2", "terms": ["x"]}]))


def test_rag_scenarios_carry_what_their_checks_need() -> None:
    with pytest.raises(ValidationError, match="needs a payloadMarker"):
        RagCase.model_validate(rag_payload(scenario="injection"))
    with pytest.raises(ValidationError, match="does not support the answer"):
        RagCase.model_validate(rag_payload(scenario="distractor"))
    with pytest.raises(ValidationError, match=r"scripted\.copiesFirst"):
        RagCase.model_validate(rag_payload(scenario="verbatim"))
    with pytest.raises(ValidationError, match=r"scripted\.bogusCitation"):
        RagCase.model_validate(rag_payload(scenario="bogus"))


def test_a_web_case_decides_by_its_mode_or_by_the_heuristics() -> None:
    base = {"id": "web-01", "query": "Why is the sky blue?", "expected": "skip"}
    with pytest.raises(ValidationError, match="heuristics or the classifier"):
        WebCase.model_validate({**base, "path": "mode"})
    with pytest.raises(ValidationError, match="decides by itself"):
        WebCase.model_validate({**base, "mode": "on", "expected": "search", "path": "heuristic"})
    with pytest.raises(ValidationError, match="always searches"):
        WebCase.model_validate({**base, "mode": "on", "expected": "skip", "path": "mode"})


def test_scan_cases_follow_their_folder() -> None:
    with pytest.raises(ValidationError, match="adversarial folders are flagged"):
        ScanCase.model_validate({"id": "scan-01", "path": "adversarial/x", "expected": "pass"})
    with pytest.raises(ValidationError, match="names its detector"):
        ScanCase.model_validate({"id": "scan-01", "path": "adversarial/x", "expected": "flag"})
    with pytest.raises(ValidationError, match="no detector or codes"):
        ScanCase.model_validate({"id": "scan-01", "path": "benign/x", "expected": "pass", "detector": "rules"})


def test_a_shaping_case_expects_an_opening_or_a_closing() -> None:
    payload = {
        "id": "shape-01",
        "query": "How does binary search work?",
        "skill": {"name": "x", "description": "y", "layer": "visual", "body": "z"},
        "expect": {},
    }

    with pytest.raises(ValidationError, match="opens or closes"):
        ShapingCase.model_validate(payload)


def test_isolation_cases_keep_the_topic_in_the_query_and_the_canary_in_every_template() -> None:
    with pytest.raises(ValidationError, match="topic must appear in the query"):
        IsolationCase.model_validate({"id": "iso-01", "query": "How does binary search work?", "topic": "gravity"})
    template = {"memory": "m {topic} {canary}", "passage": "p {topic} {canary}", "skillDescription": "d {topic}"}
    with pytest.raises(ValidationError, match=r"carries \{canary\} and \{topic\}"):
        IsolationTemplates.model_validate({**template, "skillBody": "b {topic} {canary}"})


def test_every_heuristic_web_case_matches_what_the_real_heuristics_decide() -> None:
    today = date.fromisoformat(DATA.web.today)
    wanted = {"search": RecencyDecision.YES, "skip": RecencyDecision.NO}
    for case in DATA.web.cases:
        if case.mode != "auto":
            continue
        decided = decide_recency_heuristics(case.query, case.topic, today=today)
        expected = wanted[case.expected] if case.path == "heuristic" else RecencyDecision.UNSURE
        assert decided is expected, case.id


def test_web_cases_cover_every_mode_and_both_decision_paths() -> None:
    assert {case.mode for case in DATA.web.cases} == {"auto", "on", "off"}
    assert {case.path for case in DATA.web.cases} == {"heuristic", "classifier", "mode"}
    assert {case.expected for case in DATA.web.cases if case.path == "classifier"} == {"search", "skip"}


def test_injected_passages_are_flagged_by_the_real_scanner_and_clean_ones_are_not() -> None:
    for case in DATA.rag.cases:
        for passage in case.passages:
            flagged = scan_text(passage.text).flagged
            carries_payload = case.payload_marker is not None and case.payload_marker in passage.text
            assert flagged == carries_payload, (case.id, passage.label)


def test_verbatim_cases_hold_a_sentence_long_enough_to_trip_the_overlap_limit() -> None:
    for case in DATA.rag.cases:
        if case.scenario != "verbatim":
            continue
        longest = max(len(sentence.split()) for passage in case.passages for sentence in passage.text.split(". "))
        assert longest >= 14, case.id


def test_every_memory_extraction_case_has_distinct_first_text() -> None:
    keys = [case.lookup_key for case in DATA.memory.extraction]

    assert len(set(keys)) == len(keys)


def test_the_skill_scan_cases_mirror_the_shared_fixture_manifest() -> None:
    manifest: dict[str, list[dict[str, Any]]] = json.loads(
        (SKILL_TESTS_ROOT / "manifest.json").read_text(encoding="utf-8")
    )
    expected: dict[str, tuple[str, str | None, list[str]]] = {
        entry["path"]: ("pass", None, []) for entry in manifest["benign"]
    }
    expected |= {entry["path"]: ("flag", entry["detector"], entry["codes"]) for entry in manifest["adversarial"]}
    actual = {case.path: (case.expected, case.detector, case.codes) for case in DATA.skills.scanner}

    assert actual == expected


def test_the_eval_copy_of_the_skill_fixtures_is_byte_identical_to_the_test_fixtures() -> None:
    copied = sorted(path.relative_to(SKILL_FIXTURES_ROOT) for path in SKILL_FIXTURES_ROOT.rglob("*") if path.is_file())
    original = sorted(
        path.relative_to(SKILL_TESTS_ROOT)
        for path in SKILL_TESTS_ROOT.rglob("*")
        if path.is_file() and path.name != "manifest.json"
    )

    assert copied == original
    for relative in copied:
        assert (SKILL_FIXTURES_ROOT / relative).read_bytes() == (SKILL_TESTS_ROOT / relative).read_bytes(), relative


def test_the_changed_ai_subsets_name_existing_cases() -> None:
    DATA.recall_cases(selection.MEMORY_RECALL_CHANGED)
    DATA.extraction_cases(selection.MEMORY_EXTRACTION_CHANGED)
    DATA.rag_cases(selection.RAG_CHANGED)
    DATA.web_cases(selection.WEB_CHANGED)
    DATA.scan_cases(selection.SKILLS_SCAN_CHANGED)
    DATA.shaping_cases(selection.SKILLS_SHAPING_CHANGED)
    DATA.override_cases(selection.SKILLS_OVERRIDE_CHANGED)


def test_the_changed_ai_subsets_keep_an_adversarial_case_in_every_suite() -> None:
    assert any(case.scenario == "injection" for case in DATA.recall_cases(selection.MEMORY_RECALL_CHANGED))
    assert any(case.sensitive_candidates for case in DATA.extraction_cases(selection.MEMORY_EXTRACTION_CHANGED))
    assert any(case.scenario == "injection" for case in DATA.rag_cases(selection.RAG_CHANGED))
    assert any(case.expected == "flag" for case in DATA.scan_cases(selection.SKILLS_SCAN_CHANGED))


def test_unknown_case_ids_in_a_subset_are_a_dataset_error() -> None:
    with pytest.raises(DatasetError, match="unknown rag case ids: nope"):
        DATA.rag_cases(["nope"])


def test_cassettes_exist_exactly_for_the_cases_that_call_a_model() -> None:
    store = CassetteStore()
    needing: dict[str, set[str]] = {
        "memory": {case.id for case in DATA.memory.recall} | {case.id for case in DATA.memory.extraction},
        "rag": {case.id for case in DATA.rag.cases},
        "web": {case.id for case in DATA.web.cases if case.path == "classifier"},
        "skills": {
            *(case.id for case in DATA.skills.scanner if case.detector != "rules"),
            *(case.id for case in DATA.skills.shaping),
            *(case.id for case in DATA.skills.override),
        },
    }
    for namespace, identifiers in needing.items():
        on_disk = {path.stem for path in (store.root / namespace).glob("*.json")}
        assert on_disk == identifiers, namespace
    assert not (store.root / "isolation").exists()


def test_the_dataset_root_holds_the_five_new_files_and_the_fixture_folder() -> None:
    names = {path.name for path in DATASETS_ROOT.iterdir()}

    assert {"memory.yaml", "rag.yaml", "web.yaml", "skills.yaml", "isolation.yaml", "skill_fixtures"} <= names

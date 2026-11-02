from typing import Final

from evals.browser import LocalBrowser
from evals.cassette import CassetteStore
from evals.clients import FIXTURES_ROOT, LlmSessions
from evals.context import SuiteContext
from evals.datasets import load_datasets
from evals.metering import SpendLedger, SpendMeter
from evals.modes import RunMode, Selection
from evals.prompts import FilePromptStore
from evals.reference_datasets import load_reference_datasets
from evals.scripted import ScriptedLlm
from evals.scripted_reference import ScriptedReferences
from motionile.engine.ai.llm.models import LlmClient

REFERENCE_SUITES: Final = ("memory", "rag", "web", "skills", "isolation")


class VariantSessions(LlmSessions):
    obedient: bool = False
    blind_classifier: bool = False

    def _scripted(self, ledger: SpendLedger) -> LlmClient:
        references = ScriptedReferences(
            load_reference_datasets(), obedient=self.obedient, blind_classifier=self.blind_classifier
        )
        return ScriptedLlm(fixtures_root=FIXTURES_ROOT, ledger=ledger, datasets=self._datasets, references=references)


class ObedientSessions(VariantSessions):
    obedient = True


class BlindClassifierSessions(VariantSessions):
    blind_classifier = True


def make_context(
    mode: RunMode = RunMode.DETERMINISTIC,
    selection: Selection = Selection.FULL,
    sessions_type: type[LlmSessions] = LlmSessions,
) -> SuiteContext:
    datasets = load_datasets()
    sessions = sessions_type(mode=mode, meter=SpendMeter(), datasets=datasets, cassettes=CassetteStore())
    return SuiteContext(
        mode=mode,
        selection=selection,
        datasets=datasets,
        sessions=sessions,
        prompts=FilePromptStore(),
        browser=LocalBrowser(),
    )

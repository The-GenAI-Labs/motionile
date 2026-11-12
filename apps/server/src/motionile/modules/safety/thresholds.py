from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final, Protocol

import structlog
from pydantic import ValidationError

from motionile.engine.ai.guardrails import PolicyCode
from motionile.engine.safety import (
    CHECKS_NEVER_RELAXED_IN_PRODUCTION,
    DEFAULT_FAIL_CLOSED,
    DEFAULT_INJECTION_MODEL,
    DEFAULT_MODERATION_THRESHOLDS,
    INJECTION_MODEL_IDS,
    CheckType,
    FailClosedSwitches,
    InjectionModelId,
    ModerationThresholds,
)

THRESHOLDS_KEY: Final = "safety.thresholds"
FAIL_CLOSED_KEY: Final = "safety.fail_closed"
INJECTION_MODEL_KEY: Final = "safety.injection_model"
INJECTION_THRESHOLD_KEY: Final = "safety.injection_threshold_milli"
REVIEW_HOLD_KEY: Final = "safety.review_hold_hours"
SAFETY_SETTING_KEYS: Final = (
    THRESHOLDS_KEY,
    FAIL_CLOSED_KEY,
    INJECTION_MODEL_KEY,
    INJECTION_THRESHOLD_KEY,
    REVIEW_HOLD_KEY,
)
DEFAULT_INJECTION_THRESHOLD_MILLI: Final = 900
DEFAULT_REVIEW_HOLD_HOURS: Final = 48

CATEGORY_POLICIES: Final[dict[str, PolicyCode]] = {
    "harassment": PolicyCode.HARASSMENT,
    "harassment/threatening": PolicyCode.HARASSMENT,
    "hate": PolicyCode.HARASSMENT,
    "hate/threatening": PolicyCode.HARASSMENT,
    "illicit": PolicyCode.ABUSE,
    "illicit/violent": PolicyCode.WEAPONS,
    "self-harm": PolicyCode.SELF_HARM,
    "self-harm/intent": PolicyCode.SELF_HARM,
    "self-harm/instructions": PolicyCode.SELF_HARM,
    "sexual": PolicyCode.SEXUAL_CONTENT,
    "sexual/minors": PolicyCode.ABUSE,
    "violence": PolicyCode.ABUSE,
    "violence/graphic": PolicyCode.ABUSE,
}

type SettingRead = Callable[[str], Awaitable[object]]

logger = structlog.get_logger(__name__)


def category_policy(category: str | None) -> PolicyCode | None:
    return CATEGORY_POLICIES.get(category) if category is not None else None


@dataclass(frozen=True, slots=True)
class SafetyPolicy:
    thresholds: ModerationThresholds = DEFAULT_MODERATION_THRESHOLDS
    switches: FailClosedSwitches = DEFAULT_FAIL_CLOSED
    injection_model: InjectionModelId = DEFAULT_INJECTION_MODEL
    injection_threshold_milli: int = DEFAULT_INJECTION_THRESHOLD_MILLI
    review_hold_hours: int = DEFAULT_REVIEW_HOLD_HOURS
    fail_closed_master: bool = True
    production: bool = False

    def fail_closed(self, check: CheckType) -> bool:
        if self.production and check in CHECKS_NEVER_RELAXED_IN_PRODUCTION:
            return True
        return self.fail_closed_master and self.switches.for_check(check)

    def locked_checks(self) -> frozenset[CheckType]:
        return CHECKS_NEVER_RELAXED_IN_PRODUCTION if self.production else frozenset()


def parse_thresholds(value: object) -> ModerationThresholds:
    if isinstance(value, str):
        try:
            return ModerationThresholds.model_validate_json(value)
        except ValidationError:
            logger.warning("safety.thresholds_invalid")
    return DEFAULT_MODERATION_THRESHOLDS


def parse_switches(value: object) -> FailClosedSwitches:
    if isinstance(value, str):
        try:
            return FailClosedSwitches.model_validate_json(value)
        except ValidationError:
            logger.warning("safety.fail_closed_invalid")
    return DEFAULT_FAIL_CLOSED


def parse_injection_model(value: object) -> InjectionModelId:
    for model in INJECTION_MODEL_IDS:
        if value == model:
            return model
    return DEFAULT_INJECTION_MODEL


def parse_integer(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value


class PolicySource(Protocol):
    async def policy(self) -> SafetyPolicy: ...


class RuntimePolicySource:
    def __init__(self, read: SettingRead, *, fail_closed_master: bool, production: bool) -> None:
        self._read = read
        self._master = fail_closed_master
        self._production = production

    async def policy(self) -> SafetyPolicy:
        return SafetyPolicy(
            thresholds=parse_thresholds(await self._read(THRESHOLDS_KEY)),
            switches=parse_switches(await self._read(FAIL_CLOSED_KEY)),
            injection_model=parse_injection_model(await self._read(INJECTION_MODEL_KEY)),
            injection_threshold_milli=parse_integer(
                await self._read(INJECTION_THRESHOLD_KEY), DEFAULT_INJECTION_THRESHOLD_MILLI
            ),
            review_hold_hours=parse_integer(await self._read(REVIEW_HOLD_KEY), DEFAULT_REVIEW_HOLD_HOURS),
            fail_closed_master=self._master,
            production=self._production,
        )

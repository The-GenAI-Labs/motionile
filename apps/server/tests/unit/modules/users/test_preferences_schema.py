from uuid import uuid4

import pytest
from pydantic import ValidationError

from motionile.modules.users.schemas import UserPreferencesResponse, UserPreferencesUpdateRequest

BASE = {
    "defaultStyle": None,
    "pace": "normal",
    "language": "en",
    "depth": "standard",
    "defaultVoiceId": None,
    "defaultAspect": "16:9",
    "captionsEnabled": True,
}


def test_the_new_switches_are_optional_on_update_so_older_clients_keep_working() -> None:
    request = UserPreferencesUpdateRequest.model_validate(BASE)

    assert request.memory_enabled is None
    assert request.web_search_default is None


def test_the_new_switches_are_read_in_camel_case() -> None:
    request = UserPreferencesUpdateRequest.model_validate({**BASE, "memoryEnabled": False, "webSearchDefault": "on"})

    assert request.memory_enabled is False
    assert request.web_search_default == "on"


@pytest.mark.parametrize("value", ["always", "", "AUTO", "yes", 5])
def test_an_unknown_web_search_default_is_rejected(value: object) -> None:
    with pytest.raises(ValidationError):
        UserPreferencesUpdateRequest.model_validate({**BASE, "webSearchDefault": value})


@pytest.mark.parametrize("mode", ["auto", "on", "off"])
def test_every_web_search_mode_is_accepted(mode: str) -> None:
    assert UserPreferencesUpdateRequest.model_validate({**BASE, "webSearchDefault": mode}).web_search_default == mode


def test_a_non_boolean_memory_switch_is_rejected() -> None:
    with pytest.raises(ValidationError):
        UserPreferencesUpdateRequest.model_validate({**BASE, "memoryEnabled": "maybe"})


def test_unknown_fields_are_still_forbidden() -> None:
    with pytest.raises(ValidationError):
        UserPreferencesUpdateRequest.model_validate({**BASE, "userId": str(uuid4())})


def test_the_response_always_carries_both_switches() -> None:
    response = UserPreferencesResponse.model_validate(
        {
            "default_style": None,
            "pace": "normal",
            "language": "en",
            "depth": "standard",
            "default_voice_id": None,
            "default_aspect": "16:9",
            "captions_enabled": True,
            "memory_enabled": True,
            "web_search_default": "auto",
        }
    )

    dumped = response.model_dump(by_alias=True)
    assert dumped["memoryEnabled"] is True
    assert dumped["webSearchDefault"] == "auto"
    with pytest.raises(ValidationError):
        UserPreferencesResponse.model_validate({**BASE})


def test_a_response_can_be_echoed_back_as_an_update() -> None:
    response = UserPreferencesResponse.model_validate({**BASE, "memoryEnabled": False, "webSearchDefault": "off"})

    echoed = UserPreferencesUpdateRequest.model_validate(response.model_dump(by_alias=True, mode="json"))

    assert echoed.memory_enabled is False
    assert echoed.web_search_default == "off"

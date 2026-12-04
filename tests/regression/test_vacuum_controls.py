"""Native vacuum controls resolve an exact robot and its current activity."""

from dataclasses import replace

import pytest

from custom_components.polish_context_voice.core.capabilities import plan_capability
from custom_components.polish_context_voice.core.home_model import Area, Entity, HomeModel
from custom_components.polish_context_voice.core.nlu.capabilities import parse_capability
from custom_components.polish_context_voice.core.types import Request

AREAS = [Area("kitchen", "Kuchnia", ("kuchni",)), Area("living_room", "Salon", ("salonie",))]
SALON = Entity(
    id="vacuum.salon", name="Mova", area_id="living_room", exposed=True, state="cleaning",
    attributes={"supported_features": 4 | 8 | 16 | 8192}, platform="dreame_vacuum",
)
KITCHEN = replace(
    SALON, id="vacuum.kitchen", name="Roborock", area_id="kitchen", platform="roborock",
)


def plan(text, *robots, source="living_room"):
    cap = parse_capability(text)
    assert cap is not None, text
    model = HomeModel(areas=AREAS, entities=robots)
    return plan_capability(cap, Request(text, source_area=source), model)


@pytest.mark.parametrize(("text", "target", "service"), [
    ("Wstrzymaj sprzątanie", SALON.id, "pause"),
    ("Zatrzymaj odkurzacz w kuchni", KITCHEN.id, "stop"),
    ("Odeślij odkurzacz do bazy", SALON.id, "return_to_base"),
    ("Wyślij odkurzacz Roborock do stacji", KITCHEN.id, "return_to_base"),
])
def test_exact_target_and_native_service(text, target, service):
    result = plan(text, SALON, KITCHEN)
    assert result.status == "ready" and result.targets == (target,), result
    call = result.calls[0]
    assert (call.domain, call.service, call.required_state) == ("vacuum", service, "cleaning")


def test_implicit_location_can_select_a_single_active_remote_robot():
    idle = replace(SALON, state="docked")
    assert plan("Wstrzymaj odkurzacz", idle, KITCHEN).status == "answered"
    assert plan("Wstrzymaj odkurzacz", KITCHEN).targets == (KITCHEN.id,)
    result = plan("Wstrzymaj odkurzacz w salonie", KITCHEN)
    assert result.reason == "vacuum_missing" and not result.calls
    ambiguous = plan("Wstrzymaj sprzątanie", SALON, KITCHEN, source=None)
    assert ambiguous.reason == "vacuum_ambiguous" and not ambiguous.calls
    assert plan("Zatrzymaj sprzątanie", idle, KITCHEN, source=None).targets == (KITCHEN.id,)


def test_shared_alias_uses_the_robot_in_the_satellite_room():
    local = replace(SALON, aliases=("Robot",))
    remote = replace(KITCHEN, aliases=("Robot",))
    assert plan("Zatrzymaj odkurzacz Robot", local, remote).targets == (local.id,)
    assert plan("Zatrzymaj odkurzacz Robot w kuchni", local, remote).targets == (remote.id,)


def test_resume_only_applies_to_currently_paused_robot():
    result = plan("Wznów sprzątanie", replace(SALON, state="paused"))
    assert result.status == "confirm" and result.calls[0].service == "start"
    assert result.calls[0].required_state == "paused"
    result = plan("Wznów sprzątanie", replace(SALON, state="docked"))
    assert result.status == "answered" and not result.calls


def test_missing_capability_blocked_device_and_confirmation_label():
    unsupported = plan("Wstrzymaj odkurzacz", replace(SALON, attributes={}))
    assert unsupported.reason == "capability" and not unsupported.calls
    hidden = plan("Czy odkurzacz pracuje?", replace(SALON, exposed=False))
    assert hidden.reason == "vacuum_missing"
    blocked = plan(
        "Odeślij odkurzacz do bazy", replace(SALON, labels=frozenset({"voice_high_risk"})),
    )
    assert blocked.status == "blocked" and not blocked.calls
    guarded = plan(
        "Zatrzymaj odkurzacz", replace(SALON, labels=frozenset({"voice_confirm"})),
    )
    assert guarded.status == "confirm"


@pytest.mark.parametrize("text", [
    "Nie zatrzymuj odkurzacza",
    "Wstrzymaj sprzątanie i zamknij rolety",
    "Wznów odkurzanie jutro",
    "Uruchom odkurzacz w salonie",
    "Wstrzymaj odtwarzanie",
])
def test_unrelated_or_compound_commands_stay_out_of_native_vacuum_controls(text):
    cap = parse_capability(text)
    assert cap is None or cap.domain != "vacuum"

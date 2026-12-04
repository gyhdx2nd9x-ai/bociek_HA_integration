"""Water temperature resolves to an exposed water heater, with native range checks."""

from dataclasses import replace

import pytest

from custom_components.polish_context_voice.core.capabilities import plan_capability
from custom_components.polish_context_voice.core.home_model import Area, Entity, HomeModel
from custom_components.polish_context_voice.core.nlu.capabilities import parse_capability
from custom_components.polish_context_voice.core.types import Request
from custom_components.polish_context_voice.core.water_heater import water_temperature_speech

AREAS = [
    Area("kitchen", "Kuchnia", ("kuchni",)),
    Area("bathroom", "Łazienka", ("łazience",)),
]
HEATER = Entity(
    "water_heater.central", "Bojler", "bathroom", exposed=True, state="eco",
    attributes={
        "supported_features": 1, "min_temp": 35, "max_temp": 60, "temperature_unit": "°C",
        "temperature": 48, "current_temperature": 43.7,
    },
)


def plan(text, *devices, source="kitchen"):
    cap = parse_capability(text)
    assert cap is not None, text
    model = HomeModel(areas=AREAS, entities=devices)
    return plan_capability(cap, Request(text, source_area=source), model)


@pytest.mark.parametrize("text", [
    "Ustaw temperaturę wody na 50 stopni",
    "Ustaw bojler na pięćdziesiąt stopni w łazience",
    "Ustaw bojler w łazience na 50 stopni",
])
def test_exact_target_and_service(text):
    thermostat = Entity("climate.kitchen", "Termostat", "kitchen", exposed=True, state="heat")
    result = plan(text, HEATER, thermostat)
    assert result.status == "confirm" and result.targets == (HEATER.id,), result
    assert result.area_ids == ("bathroom",)
    call = result.calls[0]
    assert (call.domain, call.service, call.data) == (
        "water_heater", "set_temperature", {"temperature": 50},
    )


def test_room_precedes_central_heater_and_never_redirects_an_explicit_room():
    text = "Jaka jest temperatura wody?"
    local = replace(HEATER, id="water_heater.kitchen", area_id="kitchen")
    assert plan(text, HEATER, local).targets == (local.id,)
    unavailable = replace(local, available=False, state="unavailable")
    result = plan(text, HEATER, unavailable)
    assert result.reason == "unavailable" and result.targets == (local.id,)
    assert result.speech == "Nie mogę ci z tym pomóc."
    result = plan("Ustaw bojler na 50 stopni w kuchni", HEATER)
    assert result.reason == "no_targets" and not result.calls
    assert plan(text, HEATER, replace(local, exposed=False)).targets == (HEATER.id,)


def test_without_local_heater_multiple_candidates_need_a_room():
    other = replace(HEATER, id="water_heater.other", area_id=None)
    result = plan("Ustaw temperaturę wody na 50 stopni", HEATER, other)
    assert result.reason == "ambiguous_target" and not result.calls


def test_requires_supported_range_and_changes_only_when_needed():
    text = "Ustaw temperaturę wody na 50 stopni"
    for changes, reason in [
        ({"max_temp": 49}, "range"),
        ({"supported_features": 0}, "capability"),
        ({"temperature_unit": None}, "capability"),
    ]:
        result = plan(text, replace(HEATER, attributes=HEATER.attributes | changes))
        assert result.reason == reason and not result.calls
    result = plan(text, replace(HEATER, attributes=HEATER.attributes | {"temperature": 50}))
    assert result.status == "answered" and not result.calls
    blocked = replace(HEATER, labels=frozenset({"voice_block"}))
    assert plan(text, blocked).reason == "no_targets"


def test_converts_ha_fahrenheit_for_both_read_and_write():
    heater = replace(
        HEATER, attributes={
            "temperature_unit": "°F", "supported_features": 1,
            "min_temp": 95, "max_temp": 140, "current_temperature": 111, "temperature": 120.2,
        },
    )
    result = plan("Ustaw bojler na 50 stopni", heater)
    assert result.calls[0].data == {"temperature": 122}
    assert water_temperature_speech(heater.attributes, "current") == "Woda ma około 44 stopni."
    assert water_temperature_speech(heater.attributes, "target") == (
        "Woda jest ustawiona na około 49 stopni."
    )
    values = heater.attributes | {"current_temperature": None}
    assert water_temperature_speech(values, "current") == (
        "Nie mam aktualnego odczytu temperatury wody."
    )


@pytest.mark.parametrize("text", [
    "Ustaw temperaturę na 21 stopni w kuchni",
    "Ustaw bojler na 50 stopni i włącz piekarnik",
    "Ustaw bojler w łazience na 50 stopni w kuchni",
    "Ustaw bojler na -50 stopni",
    "Ustaw temperaturę wody na 50 stopni potem",
])
def test_does_not_accept_other_temperature_commands_or_extra_instructions(text):
    assert parse_capability(text) is None

"""Climate presets are resolved from HA's scoped device capabilities."""

from dataclasses import replace

import pytest

from custom_components.polish_context_voice.core.capabilities import plan_capability
from custom_components.polish_context_voice.core.home_model import Area, Entity, HomeModel
from custom_components.polish_context_voice.core.nlu.capabilities import parse_capability
from custom_components.polish_context_voice.core.types import Request


@pytest.fixture
def home_with_climate():
    salon = Entity(
        "climate.salon", "Termostat salon", "living_room", exposed=True, state="heat",
        aliases=("Grzejnik",),
        attributes={
            "supported_features": 16, "preset_mode": "eco", "preset_modes": ["none", "eco"],
        },
    )
    kitchen = replace(
        salon, id="climate.kitchen", area_id="kitchen", name="Termostat kuchnia",
        attributes={
            "supported_features": 16,
            "preset_mode": "none",
            "preset_modes": ["none", "sleep", "Letni Urlop"],
        },
    )
    return HomeModel(
        areas=[Area("living_room", "Salon", ("salonie",)), Area("kitchen", "Kuchnia", ("kuchni",))],
        entities=[salon, kitchen],
    )


def plan(home, text):
    cap = parse_capability(text)
    assert cap is not None, text
    return plan_capability(cap, Request(text, source_area="living_room"), home)


@pytest.mark.parametrize(("text", "target", "mode"), [
    ("Ustaw tryb nocny w kuchni", "climate.kitchen", "sleep"),
    ("Ustaw preset letni urlop w kuchni", "climate.kitchen", "Letni Urlop"),
    ("Wyłącz preset", "climate.salon", "none"),
    ("Wyłącz preset na termostacie Grzejnik", "climate.salon", "none"),
])
def test_presets_have_one_scoped_target_and_exact_service(home_with_climate, text, target, mode):
    result = plan(home_with_climate, text)
    assert result.status == "confirm" and result.targets == (target,), result
    assert result.calls[0].service == "set_preset_mode"
    assert result.calls[0].data == {"preset_mode": mode}


def test_existing_preset_has_no_write_and_read_resolves_by_room(home_with_climate):
    result = plan(home_with_climate, "Włącz tryb ekonomiczny")
    assert result.status == "answered" and not result.calls
    result = plan(home_with_climate, "Jakie presety ma termostat w kuchni?")
    assert result.status == "ready" and result.targets == ("climate.kitchen",)
    result = plan(home_with_climate, "Włącz tryb nocny")
    assert result.reason == "preset_missing" and not result.calls


def test_presets_require_the_feature_and_reject_ambiguous_options(home_with_climate):
    kitchen = home_with_climate.entities["climate.kitchen"]
    home_with_climate.entities[kitchen.id] = replace(
        kitchen, attributes=kitchen.attributes | {"preset_modes": ["Sleep", "sleep"]},
    )
    result = plan(home_with_climate, "Włącz tryb nocny w kuchni")
    assert result.reason == "preset_ambiguous" and not result.calls
    home_with_climate.entities[kitchen.id] = replace(
        kitchen, attributes=kitchen.attributes | {"supported_features": 0},
    )
    result = plan(home_with_climate, "Włącz tryb nocny w kuchni")
    assert result.reason == "capability" and not result.calls


@pytest.mark.parametrize("text", [
    "Nie włącz trybu nocnego",
    "Ustaw preset nocny i włącz światło",
    "Ustaw tryb chłodzenia w kuchni",
])
def test_preset_parser_does_not_intercept_compound_or_hvac_commands(text):
    assert parse_capability(text) is None

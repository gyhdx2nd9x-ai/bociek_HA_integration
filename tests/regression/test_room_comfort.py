"""Room-scoped control for climate and air humidity."""

from dataclasses import replace

import pytest

from custom_components.polish_context_voice.core.home_model import Entity
from custom_components.polish_context_voice.core.types import Request


@pytest.fixture
def comfort(home):
    entries = (
        Entity("climate.living_room", "Termostat salonu", "living_room", exposed=True, state="heat",
               attributes={"hvac_modes": ["heat", "off"]}),
        Entity("climate.kuchnia", "Termostat kuchni", "kitchen", exposed=True, state="off",
               attributes={"hvac_modes": ["heat", "cool", "auto", "off"]}),
        Entity("humidifier.air", "Nawilżacz", "living_room", exposed=True, state="off",
               attributes={"min_humidity": 25, "max_humidity": 70}),
        Entity("humidifier.dryer", "Osuszacz", "living_room", exposed=True, state="on",
               device_class="dehumidifier"),
    )
    home.entities.update({e.id: e for e in entries})
    return home


def request(text):
    return Request(text, satellite_id="assist_satellite.living_room", conversation_id="comfort")


@pytest.mark.parametrize(("text", "entity", "service", "data"), [
    ("Włącz ogrzewanie", "climate.living_room", "set_hvac_mode", {"hvac_mode": "heat"}),
    ("Ustaw tryb chłodzenia w kuchni", "climate.kuchnia", "set_hvac_mode", {"hvac_mode": "cool"}),
    ("Ustaw tryb automatyczny w kuchni", "climate.kuchnia", "set_hvac_mode", {"hvac_mode": "auto"}),
    ("Wyłącz termostat", "climate.living_room", "set_hvac_mode", {"hvac_mode": "off"}),
    ("Włącz nawilżacz", "humidifier.air", "turn_on", {}),
    ("Ustaw nawilżacz na 55 procent", "humidifier.air", "set_humidity", {"humidity": 55}),
    ("Wyłącz osuszacz", "humidifier.dryer", "turn_off", {}),
])
async def test_comfort_commands_plan_one_device_and_require_consent(
    comfort, engine, executor, text, entity, service, data,
):
    result = await engine.process(request(text))
    assert result.status == "confirm" and result.targets == (entity,)
    assert not executor.calls
    result = await engine.process(request("Tak"))
    assert result.completed == (entity,)
    assert [(c.service, c.data) for c in executor.calls] == [(service, data)]


@pytest.mark.parametrize(("text", "reason"), [
    ("Ustaw tryb chłodzenia", "capability"),
    ("Ustaw nawilżacz na 75 procent", "range_or_capability"),
    ("Ustaw nawilżacz na 55,5 procent", "range_or_capability"),
])
async def test_unsupported_mode_or_value_produces_no_calls(comfort, engine, executor, text, reason):
    result = await engine.process(request(text))
    assert result.reason == reason
    assert not result.calls and not executor.calls


async def test_removed_mode_invalidates_pending_consent(comfort, engine, executor):
    assert (await engine.process(request("Ustaw tryb chłodzenia w kuchni"))).status == "confirm"
    entity_id = "climate.kuchnia"
    comfort.entities[entity_id] = replace(
        comfort.entities[entity_id], attributes={"hvac_modes": ["heat", "off"]},
    )
    result = await engine.process(request("Tak"))
    assert result.reason == "plan_changed"
    assert not result.calls and not executor.calls

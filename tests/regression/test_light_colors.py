"""Polish colors reuse the existing scoped light targets and HA capability checks."""

from dataclasses import replace

import pytest

from custom_components.polish_context_voice.core.engine import Engine
from custom_components.polish_context_voice.core.home_model import Area, Entity, HomeModel
from custom_components.polish_context_voice.core.types import Request


@pytest.fixture
def light_color_engine(home, executor):
    attributes = {
        "supported_color_modes": ["rgb", "color_temp"],
        "min_color_temp_kelvin": 2100,
        "max_color_temp_kelvin": 5200,
    }
    members = [
        Entity(
            "light.bedside_lab", "Lampka", "bedroom", exposed=True, state="off",
            labels=frozenset({"voice_primary"}), attributes=attributes,
        ),
        Entity(
            "light.table_lab", "Nad stołem", "kitchen", exposed=True, state="off",
            attributes=attributes, aliases=("nad stołem",),
        ),
        Entity(
            "switch.table_lab", "Nad stołem", "kitchen", exposed=True, state="off",
        ),
    ]
    model = HomeModel(
        areas=[*home.areas.values(), Area("bedroom", "Sypialnia")],
        entities=[
            *(
                replace(entity, attributes=attributes) if entity.id == "light.kitchen_main"
                else entity
                for entity in home.entities.values()
            ),
            *members,
        ],
    )
    return Engine(lambda: model, executor), model


@pytest.mark.parametrize(("text", "target", "data"), [
    ("Ustaw światło na czerwono", "light.bedside_lab", {"color_name": "red"}),
    ("Ustaw lampę na ciepłą biel", "light.bedside_lab", {"color_temp_kelvin": 2700}),
    ("Ustaw światło na 3 500 kelwinów", "light.bedside_lab", {"color_temp_kelvin": 3500}),
    ("Ustaw światło nad stołem na niebiesko w kuchni", "light.table_lab", {"color_name": "blue"}),
    ("Ustaw światło w kuchni na zielono", "light.kitchen_main", {"color_name": "green"}),
])
async def test_preview_resolves_color_and_white(light_color_engine, executor, text, target, data):
    engine, _ = light_color_engine
    reply = await engine.process(Request(text, source_area="bedroom", dry_run=True))
    assert reply.status == "dry_run" and reply.targets == (target,), reply
    assert reply.calls[0].service == "turn_on" and reply.calls[0].data == data
    assert not executor.calls


async def test_color_uses_a_recent_named_lamp(light_color_engine, executor):
    engine, _ = light_color_engine
    source = {"source_area": "kitchen", "conversation_id": "color"}
    first = await engine.process(Request("Włącz światło nad stołem", **source))
    assert first.completed == ("light.table_lab",), first
    changed = await engine.process(Request("Ustaw je na fioletowo", **source))
    assert changed.completed == ("light.table_lab",), changed
    assert executor.calls[-1].data == {"color_name": "purple"}


@pytest.mark.parametrize(("text", "mode", "reason"), [
    ("Ustaw światło na czerwono", "brightness", "capability"),
    ("Ustaw światło na chłodną biel", "rgb", "capability"),
    ("Ustaw światło na 9000 kelwinów", "color_temp", "range"),
])
async def test_light_validation_never_picks_a_different_target(
    light_color_engine, executor, text, mode, reason,
):
    engine, model = light_color_engine
    entity = model.entities["light.bedside_lab"]
    model.entities[entity.id] = replace(
        entity, attributes=entity.attributes | {"supported_color_modes": [mode]},
    )
    reply = await engine.process(Request(text, source_area="bedroom"))
    assert reply.reason == reason and reply.targets == (entity.id,), reply
    assert not executor.calls

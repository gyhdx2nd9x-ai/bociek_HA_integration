"""Use device tilt capabilities without sending a whole-cover action."""

from dataclasses import replace

import pytest

from custom_components.polish_context_voice.core.engine import Engine
from custom_components.polish_context_voice.core.home_model import Entity, HomeModel
from custom_components.polish_context_voice.core.types import Request


@pytest.fixture
def tilt_engine(home, executor):
    kitchen = Entity(
        "cover.slats", "Żaluzja", "kitchen", exposed=True, state="open", device_class="blind",
        attributes={
            "supported_features": 128,
            "open_tilt_position": 50,
            "closed_tilt_positions": [0, 100],
            "current_tilt_position": 100,
        },
    )
    salon = replace(
        kitchen, id="cover.native", area_id="living_room",
        attributes={"supported_features": 16 | 32},
    )
    model = HomeModel(
        areas=home.areas.values(),
        entities=[*home.entities.values(), kitchen, salon],
    )
    return Engine(lambda: model, executor), model


@pytest.mark.parametrize(("text", "entity", "service", "data"), [
    ("Otwórz lamele", "cover.native", "open_cover_tilt", {}),
    ("Zamknij lamele", "cover.native", "close_cover_tilt", {}),
    ("Otwórz lamele w kuchni", "cover.slats", "set_cover_tilt_position", {"tilt_position": 50}),
    ("Zamknij lamele w kuchni", "cover.slats", "set_cover_tilt_position", {"tilt_position": 100}),
    ("Ustaw lamele na 35 procent w kuchni", "cover.slats", "set_cover_tilt_position",
     {"tilt_position": 35}),
])
async def test_preview_slats(tilt_engine, executor, text, entity, service, data):
    engine, _ = tilt_engine
    result = await engine.process(Request(text, source_area="living_room", dry_run=True))
    assert result.status == "confirm" and result.targets == (entity,)
    assert len(result.calls) == 1
    assert result.calls[0].service == service and result.calls[0].data == data
    assert not executor.calls


async def test_confirm_rejects_changed_tilt_metadata(tilt_engine, executor):
    engine, model = tilt_engine
    source = {"source_area": "kitchen", "conversation_id": "tilt"}
    question = await engine.process(Request("Otwórz lamele", **source))
    assert question.status == "confirm" and "Otworzyć lamele" in question.speech
    entity = model.entities["cover.slats"]
    model.entities[entity.id] = replace(
        entity, attributes=entity.attributes | {"open_tilt_position": 60},
    )
    result = await engine.process(Request("Tak", **source))
    assert result.reason == "plan_changed" and not executor.calls


@pytest.mark.parametrize("text", ["Otwórz lamele", "Ustaw lamele na 101 procent"])
async def test_set_only_needs_reported_open_position_and_valid_range(tilt_engine, executor, text):
    engine, model = tilt_engine
    entity = model.entities["cover.slats"]
    model.entities[entity.id] = replace(entity, attributes={"supported_features": 128})
    result = await engine.process(Request(text, source_area="kitchen"))
    assert result.status == "blocked" and not executor.calls

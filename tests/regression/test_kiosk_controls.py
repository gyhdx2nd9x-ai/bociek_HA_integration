"""Kiosk control uses the issuing device or an explicit area."""

from dataclasses import replace

import pytest

from custom_components.polish_context_voice.core.engine import Engine
from custom_components.polish_context_voice.core.home_model import Entity, HomeModel
from custom_components.polish_context_voice.core.types import Request

SATELLITE = "assist_satellite.living_room"


def kiosk_entity(domain, suffix, area, role, device, **kwargs):
    return Entity(
        f"{domain}.{suffix}", suffix, area, exposed=True, state="off",
        device_id=device, kiosk_control=role, **kwargs,
    )


@pytest.fixture
def kiosks(home):
    controls = (
        kiosk_entity(
            "light", "panel_a", "living_room", "kiosk_screen", "kiosk_a",
            attributes={"supported_color_modes": ["brightness"]},
        ),
        kiosk_entity("light", "panel_b", "living_room", "kiosk_screen", "kiosk_b"),
        kiosk_entity("switch", "playing_b", "living_room", "kiosk_playing", "kiosk_b"),
        kiosk_entity(
            "select", "dashboard_a", "living_room", "kiosk_dashboard", "kiosk_a",
            attributes={"options": [
                "dom/przeglad", "dom/zuzycie-energii", "biuro/zuzycie-energii",
                "dom/kalendarz", "local/private", "config", "https://host.example/dom/view",
            ]},
        ),
        kiosk_entity(
            "select", "dashboard_c", "kitchen", "kiosk_dashboard", "kiosk_c",
            attributes={"options": ["kuchnia/przeglad"]},
        ),
        kiosk_entity(
            "select", "calendar_c", "kitchen", "kiosk_calendar", "kiosk_c",
            attributes={"options": ["Day", "Week", "Month", "Schedule", "Closed"]},
        ),
    )
    return HomeModel(
        areas=home.areas.values(),
        entities=[
            *home.entities.values(), *controls,
            Entity(SATELLITE, "Kiosk A", "living_room", device_id="kiosk_a"),
        ],
        satellites=home.satellites,
        devices={**home.devices, "kiosk_a": "living_room", "kiosk_b": "living_room",
                 "kiosk_c": "kitchen"},
    )


@pytest.fixture
def engine(kiosks, executor):
    return Engine(lambda: kiosks, executor)


def request(text, **kwargs):
    return Request(text, **({"satellite_id": SATELLITE, "conversation_id": "kiosk"} | kwargs))


async def test_source_device_wins_inside_a_shared_room(engine, executor):
    result = await engine.process(request("Włącz ekran"))
    assert result.completed == ("light.panel_a",)
    assert executor.calls[0].service == "turn_on"
    assert result.area_ids == ("living_room",)
    followup = await engine.process(request("Zgaś go"))
    assert "light.panel_a" not in followup.targets
    missing = await engine.process(request("Pokaż co gra"))
    assert missing.reason == "kiosk_missing"
    assert len(executor.calls) == 1


async def test_explicit_room_local_calendar_and_preview(engine, executor):
    result = await engine.process(request("Pokaż kalendarz w kuchni", dry_run=True))
    assert result.status == "dry_run"
    assert result.targets == ("select.calendar_c",)
    assert result.calls[0].service == "select_option"
    assert result.calls[0].data == {"option": "Day"}
    assert not executor.calls
    closed = await engine.process(request("Zamknij kalendarz w kuchni"))
    assert closed.completed == ("select.calendar_c",)
    assert executor.calls[-1].data == {"option": "Closed"}


async def test_ambiguity_requires_a_choice_and_an_exposed_target(kiosks, engine, executor):
    question = await engine.process(request("Włącz ekran w salonie"))
    assert question.reason == "ambiguous_target" and question.continue_conversation
    assert not executor.calls
    kiosks.entities["light.panel_b"] = replace(kiosks.entities["light.panel_b"], exposed=False)
    result = await engine.process(request("Druga"))
    assert result.reason == "plan_changed" and not executor.calls


async def test_calendar_option_removed_before_user_confirmation(kiosks, engine, executor):
    entity = kiosks.entities["select.calendar_c"]
    kiosks.entities[entity.id] = replace(entity, labels=frozenset({"voice_confirm"}))
    result = await engine.process(request("Pokaż kalendarz w kuchni"))
    assert result.status == "confirm"
    kiosks.entities[entity.id] = replace(
        kiosks.entities[entity.id], attributes={"options": ["Week"]},
    )
    reply = await engine.process(request("Tak"))
    assert reply.reason == "plan_changed" and not executor.calls


@pytest.mark.parametrize("text", ["Zgaś wszystkie światła", "Włącz lampę"])
async def test_room_light_commands_do_not_treat_screens_as_lamps(engine, text):
    result = await engine.process(request(text))
    assert not any(target.startswith("light.panel_") for target in result.targets)
    assert not any(
        option["entity_id"].startswith("light.panel_")
        for option in (result.response_data or {}).get("clarification_options", [])
    )



@pytest.mark.parametrize(("text", "target", "option"), [
    ("Pokaż pulpit dom", "dashboard_a", "dom/przeglad"),
    ("Pokaż mi pulpit dom zużycie energii", "dashboard_a", "dom/zuzycie-energii"),
    ("Pokaż pulpit kalendarz", "dashboard_a", "dom/kalendarz"),
    ("Pokaż pulpit przegląd w kuchni", "dashboard_c", "kuchnia/przeglad"),
])
async def test_dashboard_views_use_reported_routes(engine, executor, text, target, option):
    result = await engine.process(request(text))
    assert result.completed == (f"select.{target}",)
    assert executor.calls[0].data == {"option": option}


@pytest.mark.parametrize(("text", "reason"), [
    ("Pokaż pulpit", "dashboard_name"),
    ("Pokaż pulpit zużycie energii", "dashboard_ambiguous"),
    ("Pokaż pulpit private", "dashboard_missing"),
    ("Pokaż pulpit config", "dashboard_missing"),
    ("Pokaż pulpit view", "dashboard_missing"),
])
async def test_dashboard_never_guesses_or_navigates_outside_ha(engine, executor, text, reason):
    result = await engine.process(request(text))
    assert result.reason == reason and not executor.calls, result


async def test_dashboard_revalidates_before_confirming(kiosks, engine, executor):
    entity = kiosks.entities["select.dashboard_a"]
    kiosks.entities[entity.id] = replace(entity, labels=frozenset({"voice_confirm"}))
    result = await engine.process(request("Pokaż pulpit dom zużycie energii"))
    assert result.status == "confirm"
    kiosks.entities[entity.id] = replace(entity, attributes={"options": ["dom/przeglad"]})
    reply = await engine.process(request("Tak"))
    assert reply.reason == "plan_changed" and not executor.calls


@pytest.mark.parametrize(("text", "service", "data"), [
    ("Ustaw ekran na trzydzieści pięć procent", "turn_on", {"brightness_pct": 35}),
    ("Ustaw jasność ekranu na 60%", "turn_on", {"brightness_pct": 60}),
    ("Przyciemnij ekran w salonie do 25 procent", "turn_on", {"brightness_pct": 25}),
    ("Ustaw ekran na 0 procent", "turn_off", {}),
])
async def test_brightness_uses_screen_capability(engine, executor, text, service, data):
    result = await engine.process(request(text))
    assert result.completed == ("light.panel_a",), result
    assert executor.calls[0].service == service
    assert executor.calls[0].data == data


@pytest.mark.parametrize(("text", "reason"), [
    ("Ustaw ekran na 105 procent", "range"),
    ("Ustaw ekran na 30 procent w kuchni", "kiosk_missing"),
])
async def test_screen_brightness_does_not_fall_back_to_lights(engine, executor, text, reason):
    result = await engine.process(request(text))
    assert result.reason == reason and not executor.calls, result


@pytest.mark.parametrize(("text", "mode"), [
    ("Pokaż widok dnia w kuchni", "Day"),
    ("Pokaż kalendarz tygodniowy w kuchni", "Week"),
    ("Pokaż widok miesiąca w kuchni", "Month"),
    ("Pokaż listę wydarzeń na ekranie w kuchni", "Schedule"),
])
async def test_kiosk_calendar_explicit_views(engine, executor, text, mode):
    result = await engine.process(request(text))
    assert result.completed == ("select.calendar_c",), result
    assert executor.calls[0].data == {"option": mode}


async def test_screen_brightness_revalidates_before_confirmation(kiosks, engine, executor):
    screen = kiosks.entities["light.panel_a"]
    kiosks.entities[screen.id] = replace(screen, labels=frozenset({"voice_confirm"}))
    result = await engine.process(request("Ustaw ekran na 35 procent"))
    assert result.status == "confirm", result
    assert "35 procent" in result.speech
    kiosks.entities[screen.id] = replace(
        kiosks.entities[screen.id], attributes={"supported_color_modes": ["onoff"]},
    )
    reply = await engine.process(request("Tak"))
    assert reply.reason == "plan_changed" and not executor.calls, reply

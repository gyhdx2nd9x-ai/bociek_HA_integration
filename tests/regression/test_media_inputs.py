"""Select a native input without borrowing the Music Assistant queue."""

from dataclasses import replace

import pytest

from custom_components.polish_context_voice.core.capabilities import plan_capability
from custom_components.polish_context_voice.core.home_model import Area, Entity, HomeModel
from custom_components.polish_context_voice.core.nlu.capabilities import parse_capability
from custom_components.polish_context_voice.core.types import Request


@pytest.fixture
def players():
    tv = Entity(
        "media_player.tv", "Telewizor", "living_room", exposed=True, state="playing",
        device_class="tv",
        attributes={"supported_features": 2048, "source": "TV", "source_list": ["TV", "HDMI-1"]},
    )
    speaker = Entity(
        "media_player.speaker", "Głośnik", "living_room", exposed=True, state="playing",
        attributes={"supported_features": 16384},
    )
    soundbar = replace(
        tv, id="media_player.soundbar", name="Soundbar", device_class="receiver",
        area_id="kitchen",
        attributes={"supported_features": 2048, "source": "TV", "source_list": ["TV", "HDMI 2"]},
    )
    return HomeModel(
        areas=[Area("living_room", "Salon", ("salonie",)), Area("kitchen", "Kuchnia", ("kuchni",))],
        entities=[tv, speaker, soundbar],
    )


def plan(players, text, **kwargs):
    request = Request(text, **({"source_area": "living_room"} | kwargs))
    capability = parse_capability(text)
    assert capability is not None, text
    return plan_capability(capability, request, players)


@pytest.mark.parametrize(("text", "target", "source"), [
    ("Przełącz telewizor na HDMI 1", "media_player.tv", "HDMI-1"),
    ("Przełącz wejście na HDMI1", "media_player.tv", "HDMI-1"),
    ("Przełącz wejście w kuchni na HDMI2", "media_player.soundbar", "HDMI 2"),
    ("Ustaw wejście na HDMI 2 na odtwarzaczu Soundbar w kuchni",
     "media_player.soundbar", "HDMI 2"),
])
def test_uses_reported_input_and_room(players, text, target, source):
    result = plan(players, text)
    assert result.status == "confirm" and result.targets == (target,), result
    assert result.calls[0].service == "select_source"
    assert result.calls[0].data == {"source": source}
    assert source in result.speech


def test_existing_input_needs_no_write_and_queries_return_one_player(players):
    same = plan(players, "Przełącz telewizor na TV")
    assert same.status == "answered" and not same.calls
    result = plan(players, "Jakie wejścia ma telewizor?")
    assert result.status == "ready" and result.targets == ("media_player.tv",)
    result = plan(players, "Jakie wejście jest wybrane w kuchni?")
    assert result.status == "ready" and result.targets == ("media_player.soundbar",)


def test_selection_does_not_jump_rooms_or_ignore_source_collisions(players):
    result = plan(players, "Przełącz telewizor na HDMI 2")
    assert result.reason == "source_missing" and not result.calls
    tv = players.entities["media_player.tv"]
    players.entities[tv.id] = replace(
        tv, attributes=tv.attributes | {"source_list": ["HDMI-1", "HDMI 1"]},
    )
    result = plan(players, "Przełącz telewizor na HDMI 1")
    assert result.reason == "source_ambiguous" and not result.calls


def test_two_capable_players_ask_for_a_name(players):
    soundbar = players.entities["media_player.soundbar"]
    players.entities[soundbar.id] = replace(
        soundbar, area_id="living_room",
        attributes=soundbar.attributes | {"source_list": ["HDMI-1"]},
    )
    result = plan(players, "Przełącz wejście na HDMI1")
    assert result.speech == "Podaj wejście i nazwę odtwarzacza." and not result.calls

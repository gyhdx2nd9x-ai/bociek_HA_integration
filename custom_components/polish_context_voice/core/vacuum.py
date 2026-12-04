"""Whole-map Dreame cleaning and native HA vacuum controls."""

import re
from dataclasses import dataclass

from .communication import ACTION_FAILED_SPEECH
from .context import resolve_scope
from .nlu.morphology import LightMorphology
from .nlu.normalize import normalize
from .types import Call, Result, Risk


@dataclass(frozen=True)
class VacuumCommand:
    room: str | None = None


START = re.compile(
    r"^(?:odkurz|posprzataj|uruchom odkurzacz|wlacz odkurzacz|"
    r"uruchom sprzatanie|wlacz sprzatanie)(?: (.+))?$"
)
_MORPHOLOGY = LightMorphology()


def match_command(text):
    """Recognize cleaning requests before loading the device registry."""
    value = normalize(text).strip(" .!?\t\n")
    value = re.sub(r"^(?:alexa|hej bociek)[, ]+", "", value)
    return START.fullmatch(value)


def requested_room(match):
    return re.sub(r"^(?:w|we|na) ", "", match[1]) if match[1] else None


def resolve_command(match, mapped_rooms):
    """Resolve a matched request only against rooms on the active map."""
    room = requested_room(match)
    if not room:
        return VacuumCommand()
    key = _MORPHOLOGY.key(room)
    matches = [
        identifier for identifier, name in mapped_rooms.items() if key == _MORPHOLOGY.key(name)
    ]
    return VacuumCommand(room=matches[0] if len(matches) == 1 else "")


def parse(text, mapped_rooms):
    match = match_command(text)
    return resolve_command(match, mapped_rooms) if match else None


def mapped_rooms(state):
    """Read only the active map's room IDs from the Dreame vacuum state."""
    if state is None:
        return {}
    attributes = state.attributes
    rooms = attributes.get("rooms")
    if not isinstance(rooms, dict):
        return {}
    selected = attributes.get("selected_map")
    rows = rooms.get(selected)
    if not isinstance(rows, (list, tuple)):
        return {}
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        segment_id, name = row.get("id"), row.get("name")
        if (
            isinstance(segment_id, int)
            and not isinstance(segment_id, bool)
            and isinstance(name, str)
        ):
            if 1 <= segment_id <= 60 and name.strip():
                result[str(segment_id)] = name.strip()
    return result


def genius_ready(attributes):
    mode = str(attributes.get("cleangenius_mode", "")).casefold()
    return bool(attributes.get("cleangenius")) and mode in {
        "vacuum and mop", "odkurzanie i mopowanie", "odkurzanie oraz mopowanie",
    }


# VacuumEntityFeature values in HA Core. Resume uses the same service as start.
_VACUUM_FEATURES = {
    "pause": 4, "stop": 8, "return_to_base": 16, "start": 8192, "clean_area": 16384,
}


@dataclass(frozen=True)
class VacuumAction:
    service: str
    states: frozenset[str]
    otherwise: str
    success: str


VACUUM_ACTIONS = {
    "pause": VacuumAction(
        "pause", frozenset({"cleaning"}),
        "Odkurzacz teraz nie sprząta.", "Wstrzymano sprzątanie.",
    ),
    "stop": VacuumAction(
        "stop", frozenset({"cleaning", "paused", "returning"}),
        "Odkurzacz nie ma aktywnego zadania.", "Odkurzacz zatrzymany.",
    ),
    "dock": VacuumAction(
        "return_to_base", frozenset({"cleaning", "idle", "paused", "sleeping"}),
        "Odkurzacz nie może teraz wrócić do bazy.", "Odkurzacz wraca do bazy.",
    ),
    "resume": VacuumAction(
        "start", frozenset({"paused"}),
        "Nie ma wstrzymanego sprzątania.", "Wznowiono sprzątanie.",
    ),
}
VACUUM_STATES = {
    "cleaning": "Odkurzacz sprząta.",
    "paused": "Sprzątanie jest wstrzymane.",
    "docked": "Odkurzacz jest w bazie.",
    "returning": "Odkurzacz wraca do bazy.",
    "idle": "Odkurzacz jest w spoczynku.",
    "sleeping": "Odkurzacz jest w spoczynku.",
    "error": "Odkurzacz zgłasza błąd.",
}


def vacuum_supports(attributes, service):
    features = attributes.get("supported_features")
    feature = _VACUUM_FEATURES.get(service, 0)
    return isinstance(features, int) and not isinstance(features, bool) and bool(features & feature)


def vacuum_state_speech(state):
    return VACUUM_STATES.get(state, "Nie znam aktualnego stanu odkurzacza.")


def plan_vacuum_control(cap, request, model, base):
    """Choose one robot from HA metadata and constrain writes to its current state."""
    scope = resolve_scope(cap, request, model)
    if scope.error:
        return Result("clarify", "Podaj pomieszczenie odkurzacza.", reason=scope.error, **base)
    candidates = [
        entity for entity in model.entities.values()
        if entity.domain == "vacuum" and entity.exposed and "voice_block" not in entity.labels
    ]
    if cap.name:
        matches = model.match_entity_name(cap.name)
        candidates = [entity for entity in candidates if entity.id in matches]
    local = [entity for entity in candidates if entity.area_id in scope.areas]
    if scope.explicit or local:
        candidates = local
    action = VACUUM_ACTIONS.get(cap.query)
    if len(candidates) > 1 and action is not None and not cap.name:
        active = [
            entity for entity in candidates
            if entity.available and entity.state in action.states
            and vacuum_supports(entity.attributes, action.service)
        ]
        candidates = active or candidates
    if not candidates:
        return Result(
            "clarify", "Nie widzę takiego odkurzacza.", reason="vacuum_missing", **base,
        )
    if len(candidates) != 1:
        return Result(
            "clarify", "Który odkurzacz? Podaj nazwę lub pomieszczenie.",
            reason="vacuum_ambiguous", **base,
        )
    robot = candidates[0]
    base = base | {
        "targets": (robot.id,), "area_ids": (robot.area_id,) if robot.area_id else (),
    }
    if not robot.available:
        return Result("clarify", ACTION_FAILED_SPEECH, reason="vacuum_unavailable", **base)
    if cap.operation == "vacuum_status":
        return Result("ready", "", **base)
    if action is None:
        return Result("blocked", ACTION_FAILED_SPEECH, reason="capability", **base)
    if "voice_high_risk" in robot.labels or robot.members:
        return Result("blocked", ACTION_FAILED_SPEECH, reason="high_risk_disabled", **base)
    if robot.state not in action.states:
        speech = (
            vacuum_state_speech(robot.state)
            if (cap.query == "pause" and robot.state == "paused")
            or (cap.query == "dock" and robot.state in {"docked", "returning"})
            or robot.state == "error"
            else action.otherwise
        )
        return Result("answered", speech, **base)
    if not vacuum_supports(robot.attributes, action.service):
        return Result(
            "blocked", "Ten odkurzacz nie obsługuje tej funkcji.", reason="capability", **base,
        )
    call = Call("vacuum", action.service, (robot.id,), required_state=robot.state)
    if cap.query == "resume" or "voice_confirm" in robot.labels:
        question = {
            "pause": f"Wstrzymać sprzątanie odkurzacza „{robot.name}”?",
            "stop": f"Zatrzymać „{robot.name}”?",
            "dock": f"Odesłać „{robot.name}” do bazy?",
            "resume": f"Wznowić sprzątanie odkurzaczem „{robot.name}”?",
        }[cap.query]
        return Result(
            "confirm", question, calls=(call,),
            risk=Risk.MEDIUM, reason="confirmation_required", **base,
        )
    return Result("ready", action.success, calls=(call,), **base)

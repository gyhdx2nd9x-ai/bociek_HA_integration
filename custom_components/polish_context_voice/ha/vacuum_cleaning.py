"""Whole-program and area cleaning with the HA vacuum registry and services."""

from collections.abc import Mapping

from homeassistant.helpers import entity_registry as er

from ..core.communication import ACTION_FAILED_SPEECH
from ..core.context import resolve_scope
from ..core.types import Call, Result, Risk
from ..core.vacuum import vacuum_state_speech, vacuum_supports


def area_segments(hass, entity_id, area_id):
    """Read the configured segment IDs in the same order used by HA clean_area."""
    entry = er.async_get(hass).async_get(entity_id)
    options = entry.options.get("vacuum", {}) if entry else {}
    mapping = options.get("area_mapping") if isinstance(options, Mapping) else None
    segments = mapping.get(area_id) if isinstance(mapping, Mapping) else None
    if (
        isinstance(segments, (list, tuple)) and segments
        and all(isinstance(segment, str) and segment for segment in segments)
    ):
        return tuple(dict.fromkeys(segments))
    return ()


def plan_native_cleaning(hass, cap, request, model):
    base = {"confidence": 0.99, "confidence_class": "high", "risk": Risk.MEDIUM}

    def fail(reason, speech, status="clarify"):
        return Result(status, speech, reason=reason, **base), ()

    scope = resolve_scope(cap, request, model)
    if scope.error:
        return fail(scope.error, "Podaj pomieszczenie do sprzątania.")
    area_id = None
    if scope.explicit:
        matches = model.location_index[model.location_key(cap.location)]
        kind, area_id = next(iter(matches))
        if kind != "area":
            return fail("vacuum_room_not_mapped", "Podaj jedno pomieszczenie do sprzątania.")
    service = "clean_area" if area_id else "start"
    candidates = [
        robot for robot in model.entities.values()
        if robot.domain == "vacuum" and robot.platform != "dreame_vacuum" and robot.exposed
        and not robot.members and not robot.labels & {"voice_block", "voice_high_risk"}
        and vacuum_supports(robot.attributes, service)
    ]
    segments = {}
    if area_id:
        segments = {robot.id: area_segments(hass, robot.id, area_id) for robot in candidates}
        candidates = [robot for robot in candidates if segments[robot.id]]
        if not candidates:
            return fail("vacuum_room_not_mapped", "To pomieszczenie nie jest przypisane do robota.")
    elif scope.areas and (
        local := [robot for robot in candidates if robot.area_id in scope.areas]
    ):
        candidates = local
    if len(candidates) > 1:
        primary = [robot for robot in candidates if "voice_primary" in robot.labels]
        if len(primary) != 1:
            return fail("vacuum_ambiguous", "Do tego polecenia pasuje kilka odkurzaczy.")
        candidates = primary
    if not candidates:
        return fail("vacuum_missing", "Nie widzę odkurzacza, który może rozpocząć sprzątanie.")
    robot = candidates[0]
    base["targets"] = (robot.id,)
    area = area_id or robot.area_id
    base["area_ids"] = (area,) if area else ()
    if not robot.available:
        return fail("vacuum_unavailable", ACTION_FAILED_SPEECH)
    if robot.state not in {"idle", "docked", "sleeping"}:
        return Result(
            "answered", vacuum_state_speech(robot.state), reason="vacuum_busy", **base,
        ), ()
    data = {"cleaning_area_id": [area_id]} if area_id else {}
    call = Call("vacuum", service, (robot.id,), data, required_state=robot.state)
    if "voice_confirm" in robot.labels:
        place = f" w pomieszczeniu „{model.areas[area_id].name}”" if area_id else ""
        return Result(
            "confirm", f"Rozpocząć sprzątanie{place} odkurzaczem „{robot.name}”?",
            calls=(call,), reason="confirmation_required", **base,
        ), segments.get(robot.id, ())
    return Result("ready", "", calls=(call,), **base), segments.get(robot.id, ())

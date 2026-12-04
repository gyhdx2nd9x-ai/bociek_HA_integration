"""Explicit capabilities and risk thresholds, independent of parser and LLM."""

import math

from ..capability_catalog import definition_for, prepare_entity
from ..capability_contracts import annotate_capability
from ..communication import ACTION_FAILED_SPEECH
from ..cover_tilt import tilt_call
from ..kiosk import confirmation_prompt, control_call, dashboard_options
from ..light_color import COLOR_ACTIONS, color_error
from ..types import Action, Call, Result, Risk

THRESHOLDS = {Risk.LOW: 0.85, Risk.MEDIUM: 0.97, Risk.HIGH: 1.0}
HVAC_MODE_SPEECH = {
    "heat": "ogrzewanie",
    "cool": "chłodzenie",
    "auto": "automatyczny",
    "off": "wyłączony",
}


def evaluate(proposal, resolution):
    entities = resolution.entities
    confidence = proposal.confidence
    base = dict(
        targets=tuple(e.id for e in entities),
        area_ids=resolution.area_ids,
        confidence=confidence,
        route=proposal.origin,
        confidence_class="high"
        if confidence >= 0.97
        else "medium"
        if confidence >= 0.85
        else "low",
    )
    if resolution.target_unavailable:
        return Result("clarify", ACTION_FAILED_SPEECH, reason=resolution.error, **base)
    if resolution.error == "kiosk_missing":
        return Result("clarify", "Brakuje tej funkcji ekranu.", reason=resolution.error, **base)
    if resolution.error:
        return Result(
            "clarify",
            "Doprecyzuj pomieszczenie lub nazwę urządzenia. "
            "Sprawdź też role głosowe i dostępność encji.",
            reason=resolution.error,
            **base,
        )
    if resolution.state_filtered:
        unknown = resolution.unknown_state_count
        base["response_data"] = {"light_state": {"unknown": unknown}}
        if not entities:
            return Result(
                "answered",
                "Nie udało się sprawdzić, czy pozostałe światła są zapalone." if unknown else
                "Żadne z tych świateł się nie świeci.",
                reason="unknown_light_state" if unknown else "no_lit_lights",
                **base,
            )
    risk = Risk.LOW
    if any(
        e.domain in {"lock", "alarm_control_panel"}
        or e.device_class in {"garage", "gate", "door", "lock"}
        or "voice_high_risk" in e.labels
        for e in entities
    ):
        risk = Risk.HIGH
    elif proposal.action != Action.KIOSK and any(
        e.domain in {"cover", "climate", "humidifier", "switch", "media_player"} for e in entities
    ):
        risk = Risk.MEDIUM
    base["risk"] = risk
    if risk == Risk.HIGH:
        return Result(
            "blocked",
            "Sterowanie zabezpieczeniami nie jest obsługiwane w MVP.",
            reason="high_risk_disabled",
            **base,
        )
    if not math.isfinite(confidence) or confidence < THRESHOLDS[risk]:
        return Result("clarify", "Powtórz dokładnie polecenie.", reason="confidence", **base)
    calls = []
    definition = definition_for(proposal.action)
    facts = None
    for entity in entities:
        action = proposal.action
        data = {}
        service = action.value
        if action in {Action.ON, Action.OFF}:
            if entity.domain == "fan":
                feature = 32 if action == Action.ON else 16
                if not entity.attributes.get("supported_features", 0) & feature:
                    return Result(
                        "blocked", "Wentylator nie obsługuje tej operacji.",
                        reason="capability", **base,
                    )
            elif entity.domain not in {"light", "switch", "media_player", "humidifier"}:
                return Result(
                    "blocked", "Ta operacja nie jest obsługiwana.", reason="capability", **base
                )
        elif definition is not None:
            prepared = prepare_entity(definition, proposal, entity)
            facts = prepared.facts
            if prepared.status != "ready":
                return annotate_capability(
                    Result(prepared.status, prepared.speech, reason=prepared.reason, **base),
                    definition,
                    facts,
                )
            calls.append(prepared.call)
            continue
        elif action in {Action.OPEN, Action.CLOSE}:
            required = 1 if action == Action.OPEN else 2
            if (
                entity.domain != "cover"
                or not entity.attributes.get("supported_features", 0) & required
            ):
                return Result(
                    "blocked", "Roleta nie obsługuje tej operacji.", reason="capability", **base
                )
        elif action in {Action.COVER_POSITION, Action.FAN_SPEED}:
            domain, feature, device, parameter = (
                ("cover", 4, "Roleta", "position") if action == Action.COVER_POSITION else
                ("fan", 1, "Wentylator", "percentage")
            )
            if (
                entity.domain != domain
                or not entity.attributes.get("supported_features", 0) & feature
            ):
                return Result(
                    "blocked", f"{device} nie obsługuje takiej regulacji.",
                    reason="capability", **base,
                )
            value = proposal.value
            if value is None or not 0 <= value <= 100 or value != int(value):
                return Result(
                    "blocked", "Podaj pełną wartość od 0 do 100 procent.",
                    reason="range", **base,
                )
            data = {parameter: int(value)}
        elif action in COLOR_ACTIONS:
            if entity.domain != "light" or entity.kiosk_control:
                return Result("blocked", "Wybierz lampę.", reason="capability", **base)
            service = "turn_on"
            data = (
                {"color_name": proposal.mode} if action == Action.LIGHT_COLOR
                else {"color_temp_kelvin": proposal.value}
            )
            if denied := color_error(entity.attributes, data):
                reason, speech = denied
                return Result("blocked", speech, reason=reason, **base)
        elif action == Action.COVER_TILT:
            planned = tilt_call(entity.attributes, proposal.mode, proposal.value)
            if entity.domain != "cover" or planned is None:
                return Result(
                    "blocked", "Nie mogę tak ustawić lameli.", reason="capability", **base,
                )
            service, data = planned
        elif action == Action.KIOSK:
            if planned := control_call(entity, proposal):
                service, data = planned
            elif proposal.kind == "kiosk_screen" and proposal.mode == "brightness":
                value = proposal.value
                if type(value) not in (int, float) or not 0 <= value <= 100:
                    return Result(
                        "blocked", "Podaj jasność od 0 do 100 procent.", reason="range", **base
                    )
                return Result(
                    "blocked", "Ten ekran nie ma regulacji jasności.", reason="capability", **base
                )
            elif proposal.kind == "kiosk_dashboard":
                if not proposal.name:
                    return Result("clarify", "Który pulpit?", reason="dashboard_name", **base)
                if dashboard_options(entity, proposal.name):
                    return Result(
                        "clarify", "Podaj nazwę pulpitu i widoku.",
                        reason="dashboard_ambiguous", **base,
                    )
                return Result(
                    "clarify", "Nie ma takiego widoku na tym ekranie.",
                    reason="dashboard_missing", **base,
                )
            else:
                return Result(
                    "blocked", "Ekran nie obsługuje tej funkcji.", reason="capability", **base
                )
        elif action == Action.HVAC_MODE:
            modes = entity.attributes.get("hvac_modes")
            if (
                entity.domain != "climate" or proposal.mode not in HVAC_MODE_SPEECH
                or not isinstance(modes, (list, tuple)) or proposal.mode not in modes
            ):
                return Result(
                    "blocked", "Urządzenie nie obsługuje tego trybu.", reason="capability", **base
                )
            data = {"hvac_mode": proposal.mode}
        elif action == Action.HUMIDITY:
            lower = entity.attributes.get("min_humidity", 0)
            upper = entity.attributes.get("max_humidity", 100)
            value = proposal.value
            if (
                entity.domain != "humidifier" or type(value) not in (int, float)
                or type(lower) not in (int, float) or type(upper) not in (int, float)
                or not 0 <= value <= 100 or not lower <= value <= upper or value != int(value)
            ):
                return Result(
                    "blocked", "Nie mogę ustawić takiej wilgotności.",
                    reason="range_or_capability", **base,
                )
            data = {"humidity": int(value)}
        elif action == Action.SET_TEMPERATURE:
            lower = entity.attributes.get("min_temp", 7)
            upper = entity.attributes.get("max_temp", 30)
            if (
                entity.domain != "climate"
                or not entity.attributes.get("supported_features", 0) & 1
                or proposal.value is None
                or not math.isfinite(proposal.value)
                or not max(7, lower) <= proposal.value <= min(30, upper)
                or entity.attributes.get("temperature_unit", "°C") != "°C"
            ):
                return Result(
                    "blocked",
                    "Temperatura jest poza zakresem lub urządzenie nie obsługuje tej operacji.",
                    reason="range_or_capability",
                    **base,
                )
            data = {"temperature": proposal.value}
        calls.append(Call(
            entity.domain, service, (entity.id,), data,
            required_state="on" if resolution.state_filtered else None,
        ))
    base["calls"] = tuple(calls)
    confirmation = (
        risk == Risk.MEDIUM
        or proposal.origin == "llm"
        or any("voice_confirm" in e.labels for e in entities)
    )
    if confirmation:
        names = ", ".join(e.name for e in entities)
        if proposal.action == Action.KIOSK:
            prompt = confirmation_prompt(proposal, names)
        elif proposal.action == Action.HVAC_MODE:
            prompt = (
                f"Wyłączyć „{names}”?" if proposal.mode == "off" else
                f"Ustawić tryb „{HVAC_MODE_SPEECH[proposal.mode]}” w „{names}”?"
            )
        elif proposal.action == Action.HUMIDITY:
            prompt = f"Ustawić „{names}” na {proposal.value:g} procent?"
        elif proposal.action in COLOR_ACTIONS:
            prompt = (
                f"Ustawić barwę „{names}” na {proposal.value} kelwinów?"
                if proposal.action == Action.LIGHT_WHITE else f"Zmienić kolor „{names}”?"
            )
        elif proposal.action == Action.COVER_TILT:
            if proposal.mode == "position":
                prompt = f"Ustawić lamele w „{names}” na {proposal.value:g} procent?"
            else:
                verb = "Otworzyć" if proposal.mode == "open" else "Zamknąć"
                prompt = f"{verb} lamele w „{names}”?"
        elif proposal.action in {Action.COVER_POSITION, Action.FAN_SPEED}:
            parameter = "pozycję" if proposal.action == Action.COVER_POSITION else "prędkość"
            device = "urządzenia" if len(entities) == 1 else "urządzeń"
            quoted_names = ", ".join(f"„{entity.name}”" for entity in entities)
            prompt = f"Ustawić {parameter} {device} {quoted_names} na {proposal.value:g} procent?"
        else:
            operation = {
                Action.ON: "włączyć",
                Action.OFF: "wyłączyć",
                Action.OPEN: "otworzyć",
                Action.CLOSE: "zamknąć",
                Action.BRIGHTNESS: f"ustawić jasność {proposal.value}%",
                Action.SET_TEMPERATURE: f"ustawić temperaturę {proposal.value}°C",
            }[proposal.action]
            prompt = f"Czy {operation}: {names}? Powiedz „potwierdzam” lub „anuluj”."
        if resolution.unknown_state_count:
            prompt += " Brakuje odczytu stanu pozostałych świateł."
        return annotate_capability(
            Result(
                "confirm",
                prompt,
                reason="confirmation_required",
                **base,
            ),
            definition,
            facts,
        )
    return annotate_capability(Result("ready", "Gotowe.", **base), definition, facts)

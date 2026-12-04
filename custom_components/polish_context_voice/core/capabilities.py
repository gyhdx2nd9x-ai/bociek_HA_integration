"""Resolve additional HA capabilities against the same exposure and area model."""

from .climate_presets import PRESET_NAMES, match_presets, preset_options
from .communication import ACTION_FAILED_SPEECH
from .context import resolve_scope
from .maintenance import plan_maintenance
from .media_inputs import SELECT_SOURCE, match_sources, source_options
from .routines import BUTTON_BLOCKED_CLASSES, BUTTON_DOMAINS, ROUTINE_SERVICES
from .types import Call, Result, Risk
from .vacuum import plan_vacuum_control
from .water_heater import heater_temperature, supports_target_temperature, target_in_range
from .weather import unavailable_weather_speech

MEDIA_FEATURES = {
    "media_pause": 1,
    "media_play": 16384,
    "media_next_track": 32,
    "media_previous_track": 16,
    "volume_set": 4,
    "volume_up": 1024,
    "volume_down": 1024,
    "mute": 8,
    "unmute": 8,
    "select_source": SELECT_SOURCE,
}
READ_OPERATIONS = {
    "maintenance",
    "time",
    "date",
    "state",
    "sensor",
    "weather",
    "forecast",
    "calendar",
    "todo_read",
    "media_inputs",
    "climate_presets",
    "water_temperature",
    "vacuum_status",
}
GLOBAL_DOMAINS = {"todo", "weather", "calendar", *ROUTINE_SERVICES}
READ_DOMAINS = {"sensor", "binary_sensor", "light", "switch", "cover", "climate", "media_player"}


def plan_capability(cap, request, model):
    base = dict(
        route="ha_native",
        confidence=0.99,
        confidence_class="high",
        conversation_id=request.conversation_id,
    )

    def fail(reason, speech=None, status="clarify"):
        if speech is None and cap.domain == "weather":
            if reason in {"no_targets", "unavailable"}:
                speech = unavailable_weather_speech(cap.operation, cap.kind)
            elif reason == "ambiguous_target":
                speech = "Mam kilka źródeł pogody i nie wiem, którego użyć."
        if speech is None and water_heater:
            speech = {
                "no_targets": "Nie mam dostępu do podgrzewacza wody.",
                "unavailable": ACTION_FAILED_SPEECH,
                "ambiguous_target": "Który podgrzewacz? Podaj pomieszczenie.",
                "unknown_location": "Nie znam takiego pomieszczenia.",
            }.get(reason)
        if speech is None and cap.operation == "routine":
            speech = {
                "no_targets": "Nie widzę takiej akcji.",
                "unavailable": ACTION_FAILED_SPEECH,
                "ambiguous_target": "Podaj pomieszczenie lub dokładniejszą nazwę.",
            }.get(reason)
        if speech is None:
            speech = "Doprecyzuj nazwę lub pomieszczenie. Sprawdź udostępnienie encji i etykiety."
        return Result(status, speech, reason=reason, **base)

    water_heater = cap.domain == "water_heater"
    media_input = cap.operation in {"select_source", "media_inputs"}
    climate_preset = cap.operation in {"set_preset_mode", "climate_presets"}
    if cap.scope not in ("", "house"):
        return fail("invalid_scope", "Ten zakres pytania nie jest obsługiwany.", "blocked")
    house = cap.scope == "house"
    if house:
        allowed_house = (
            cap.operation == "state"
            and cap.name is None
            and (
                (
                    cap.domain == "light"
                    and cap.kind == "on"
                    and cap.query in {"", "any_on", "which_on", "all_off"}
                )
                or (
                    cap.domain == "binary_sensor"
                    and cap.kind in {"window", "door"}
                    and cap.query in {"open", "closed", "all_open", "which_open", "which_closed"}
                )
            )
        )
        if not allowed_house:
            return fail("unsupported_scope", "Ten zakres pytania nie jest obsługiwany.", "blocked")
        if cap.location is not None:
            return fail(
                "conflicting_scope", "Wskaż jedno miejsce: pomieszczenie, piętro lub cały dom."
            )
    if cap.domain == "vacuum":
        return plan_vacuum_control(cap, request, model, base)
    if cap.operation == "maintenance":
        return plan_maintenance(cap, request, model)
    if cap.operation in {"time", "date"}:
        return Result("ready", "", **base)
    if house:
        # An explicit whole-house read includes permitted entities without an Area.
        # It never changes the source Area or the scope of any write operation.
        areas = ()
    else:
        scope = resolve_scope(cap, request, model)
        if scope.error:
            return fail(scope.error)
        # Lists/weather/calendars belong to the household unless explicitly named/scoped.
        areas = scope.areas if cap.domain not in GLOBAL_DOMAINS or scope.explicit else ()
    candidates = [e for e in model.entities.values() if e.exposed and "voice_block" not in e.labels]

    if water_heater:
        candidates = [e for e in candidates if e.domain == "water_heater"]
        local = [e for e in candidates if e.area_id in areas]
        if scope.explicit or local:
            candidates = local
        elif len(candidates) > 1:
            return fail("ambiguous_target")
    elif areas:
        candidates = [e for e in candidates if e.area_id in areas]
    elif cap.domain not in GLOBAL_DOMAINS and not cap.name and not house:
        if media_input:
            return fail("missing_area", "Wskaż odtwarzacz albo pokój.")
        if climate_preset:
            return fail("missing_area", "Wskaż termostat albo pokój.")
        if cap.kind in {"window", "door"}:
            return fail("missing_area", "W którym pomieszczeniu mam sprawdzić?")
        return fail("missing_area")
    if cap.operation == "routine" and cap.domain == "button":
        candidates = [e for e in candidates if e.domain in BUTTON_DOMAINS]
    elif cap.domain and not water_heater:
        candidates = [e for e in candidates if e.domain == cap.domain]
    elif cap.operation == "state":
        candidates = [e for e in candidates if e.domain in READ_DOMAINS]
    if cap.name:
        matches = model.match_entity_name(cap.name)
        candidates = [e for e in candidates if e.id in matches]
        if cap.operation == "routine" and cap.domain in {"automation", "button"} and not areas:
            local = [e for e in candidates if e.area_id in scope.areas]
            candidates = local or candidates
    if media_input and cap.kind == "tv":
        candidates = [e for e in candidates if e.device_class == "tv"]
    if media_input and not cap.name and len(candidates) > 1:
        # Use what the devices in this room actually expose before asking for a name.
        capable = [e for e in candidates if source_options(e.attributes)]
        if cap.operation == "select_source":
            matched = [
                e for e in capable if match_sources(source_options(e.attributes), cap.payload)
            ]
            capable = matched or capable
        candidates = capable or candidates
    if cap.kind in {"window", "door", "humidity"}:
        candidates = [e for e in candidates if e.device_class == cap.kind]
    if cap.kind == "shopping" and not cap.name:
        candidates = [e for e in candidates if "voice_shopping" in e.labels]
    aggregate = cap.operation == "state" and not cap.name
    if aggregate:
        candidates = [e for e in candidates if "voice_exclude_all" not in e.labels]
    if len(candidates) > 1 and not aggregate:
        primary = [e for e in candidates if "voice_primary" in e.labels]
        if cap.name or len(primary) != 1:
            if water_heater:
                return fail("ambiguous_target", "W tym miejscu pasuje kilka podgrzewaczy.")
            if climate_preset:
                return fail("ambiguous_target", "Podaj też nazwę termostatu.")
            return fail(
                "ambiguous_target",
                ("Podaj wejście i nazwę odtwarzacza." if cap.operation == "select_source"
                 else "Podaj nazwę odtwarzacza.") if media_input else None,
            )
        candidates = primary
    if not candidates:
        if media_input:
            return fail("no_targets", "Nie mam dostępu do takiego odtwarzacza.")
        if cap.domain == "calendar":
            return fail(
                "no_targets",
                "Nie mam dostępnego kalendarza dla tego pytania. "
                "Sprawdź jego udostępnienie asystentowi.",
            )
        if cap.domain == "todo":
            return fail(
                "no_targets",
                "Nie mam dostępnej listy zakupów dla tego polecenia. "
                "Sprawdź jej udostępnienie i przypisanie roli listy zakupów.",
            )
        if cap.kind in {"window", "door"}:
            noun = "okien" if cap.kind == "window" else "drzwi"
            return fail(
                "no_targets",
                f"Nie mam dostępnych czujników {noun} w wybranym miejscu. "
                "Sprawdź, czy są udostępnione asystentowi.",
            )
        if cap.operation == "state" and cap.domain == "light" and cap.kind == "on":
            return fail(
                "no_targets",
                "Nie mam dostępnych świateł do sprawdzenia w wybranym miejscu. "
                "Sprawdź, czy są udostępnione asystentowi.",
            )
        return fail("no_targets")
    entities = tuple(sorted(candidates, key=lambda e: e.id))
    if water_heater:
        areas = (entities[0].area_id,) if entities[0].area_id else ()
    base.update(targets=tuple(e.id for e in entities), area_ids=areas)
    if cap.operation not in {"state", "sensor"} and any(not e.available for e in entities):
        return fail("unavailable")
    if cap.operation in READ_OPERATIONS:
        if cap.operation == "media_inputs" and not source_options(entities[0].attributes):
            return fail("capability", "Odtwarzacz nie udostępnia wejść.", "blocked")
        if cap.operation == "climate_presets" and not preset_options(entities[0].attributes):
            return fail("capability", "Termostat nie udostępnia presetów.", "blocked")
        if (
            cap.operation == "forecast"
            and not entities[0].attributes.get("supported_features", 0) & 1
        ):
            return fail("capability", "To źródło pogody nie udostępnia prognozy dziennej.")
        return Result("ready", "", **base)
    if any("voice_high_risk" in e.labels for e in entities):
        return fail(
            "high_risk_disabled", "Ta encja jest oznaczona jako wysokiego ryzyka.", "blocked"
        )
    entity = entities[0]
    # These services may act on a group internally. Do not infer unseen members.
    if entity.members or len(entity.attributes.get("group_members") or ()) > 1:
        return fail("group_unsupported", "Wybierz pojedynczą encję zamiast grupy.", "blocked")
    features = entity.attributes.get("supported_features", 0)
    service, data, required_state = cap.operation, {}, None
    if cap.domain == "media_player":
        required = MEDIA_FEATURES[cap.operation]
        if not features & required:
            return fail("capability", "Odtwarzacz nie obsługuje tej operacji.", "blocked")
        if cap.operation == "volume_set":
            if cap.value is None or not 0 <= cap.value <= 100:
                return fail("range", "Głośność musi wynosić od 0 do 100 procent.", "blocked")
            data = {"volume_level": cap.value / 100}
        elif cap.operation == "select_source":
            options = source_options(entity.attributes)
            matches = match_sources(options, cap.payload)
            if not matches:
                return fail("source_missing", "Odtwarzacz nie ma takiego wejścia.")
            if len(matches) > 1:
                return fail("source_ambiguous", "Pasuje kilka wejść. Podaj pełną nazwę.")
            if entity.attributes.get("source") == matches[0]:
                return Result(
                    "answered", "To wejście jest już wybrane.", reason="source_already_selected",
                    **base,
                )
            data = {"source": matches[0]}
        elif cap.operation in {"mute", "unmute"}:
            service, data = "volume_mute", {"is_volume_muted": cap.operation == "mute"}
    elif cap.operation == "set_water_temperature":
        if not supports_target_temperature(entity.attributes):
            return fail("capability", "Ten podgrzewacz nie pozwala ustawić temperatury.", "blocked")
        target = heater_temperature(cap.value, entity.attributes.get("temperature_unit"))
        if target is None:
            return fail("capability", "Nie mogę ustawić temperatury wody.", "blocked")
        if not target_in_range(entity.attributes, target):
            return fail("range", "Ta temperatura jest poza zakresem podgrzewacza.", "blocked")
        if entity.attributes.get("temperature") == target:
            return Result("answered", "Taka temperatura jest już ustawiona.", **base)
        service, data = "set_temperature", {"temperature": target}
    elif cap.operation == "set_preset_mode":
        options = preset_options(entity.attributes)
        if not options:
            return fail("capability", "Termostat nie udostępnia presetów.", "blocked")
        matches = match_presets(options, cap.payload)
        if not matches:
            return fail("preset_missing", "Termostat nie udostępnia takiego trybu.")
        if len(matches) > 1:
            return fail("preset_ambiguous", "Pasuje kilka presetów. Podaj pełną nazwę.")
        if entity.attributes.get("preset_mode") == matches[0]:
            return Result("answered", "Ten tryb jest już ustawiony.", **base)
        data = {"preset_mode": matches[0]}
    elif cap.operation == "todo_add":
        if not features & 1:
            return fail("capability", "Ta lista nie obsługuje dodawania pozycji.", "blocked")
        service, data = "add_item", {"item": cap.payload}
    elif cap.operation == "routine":
        service = ROUTINE_SERVICES.get(entity.domain)
        if not service or (entity.domain in BUTTON_DOMAINS and (
            entity.device_class in BUTTON_BLOCKED_CLASSES
        )):
            return fail("capability", "Nie mogę wykonać tej akcji głosem.", "blocked")
        if "voice_routine" not in entity.labels:
            return fail(
                "routine_not_approved",
                "Ta akcja nie jest dostępna głosowo.",
                "blocked",
            )
        if entity.domain == "automation":
            if entity.state != "on":
                return fail("automation_disabled", "Automatyzacja jest wyłączona.", "blocked")
            required_state = "on"
            data = {"skip_condition": False}
    elif cap.operation in {"announce", "ask"}:
        required = 1 if cap.operation == "announce" else 2
        if "voice_announce" not in entity.labels or not features & required:
            return fail(
                "satellite_capability",
                "Satelita wymaga etykiety voice_announce i obsługi tej akcji.",
                "blocked",
            )
        if entity.id == request.satellite_id or (
            request.device_id and entity.device_id == request.device_id
        ):
            return fail(
                "same_satellite",
                "Wskaż innego satelitę. Pytanie do tego urządzenia uruchom z automatyzacji HA.",
                "blocked",
            )
        if entity.state != "idle":
            return fail("satellite_busy", "Ten satelita obsługuje teraz rozmowę.")
        if cap.operation == "announce":
            data = {"message": cap.payload}
        else:
            service = "ask_question"
            data = {
                "question": cap.payload,
                "answers": [
                    {"id": "yes", "sentences": ["tak", "tak proszę", "potwierdzam"]},
                    {"id": "no", "sentences": ["nie", "nie dziękuję", "anuluj"]},
                ],
            }
    else:
        return fail("unsupported_capability", status="blocked")
    base["calls"] = (
        Call(entity.domain, service, (entity.id,), data, required_state=required_state),
    )
    base["risk"] = Risk.MEDIUM
    if cap.operation == "set_water_temperature":
        unit = "stopień" if cap.value == 1 else "stopnie" if (
            cap.value % 10 in {2, 3, 4} and cap.value % 100 not in {12, 13, 14}
        ) else "stopni"
        return Result(
            "confirm", f"Ustawić „{entity.name}” na {cap.value} {unit}?",
            reason="confirmation_required", **base,
        )
    if cap.operation == "set_preset_mode":
        mode = data["preset_mode"]
        speech = (
            f"Wyłączyć preset termostatu „{entity.name}”?" if mode == "none" else
            f"Ustawić tryb {PRESET_NAMES.get(mode, mode)} na termostacie „{entity.name}”?"
        )
        return Result("confirm", speech, reason="confirmation_required", **base)
    if cap.operation == "select_source":
        return Result(
            "confirm", f"Przełączyć „{entity.name}” na {data['source']}?",
            reason="confirmation_required", **base,
        )
    if cap.operation == "routine":
        verb = "Nacisnąć" if entity.domain in BUTTON_DOMAINS else "Uruchomić"
        return Result(
            "confirm", f"{verb} „{entity.name}”?", reason="confirmation_required", **base,
        )
    description = {
        "media_pause": "wstrzymać odtwarzanie",
        "media_play": "wznowić odtwarzanie",
        "media_next_track": "przejść do następnego utworu",
        "media_previous_track": "przejść do poprzedniego utworu",
        "volume_up": "zwiększyć głośność",
        "volume_down": "zmniejszyć głośność",
        "volume_set": f"ustawić głośność na {cap.value}%",
        "mute": "wyciszyć",
        "unmute": "przywrócić dźwięk",
        "todo_add": f"dodać: {cap.payload}",
        "announce": f"ogłosić: {cap.payload}",
        "ask": f"zadać pytanie: {cap.payload}",
    }[cap.operation]
    return Result(
        "confirm",
        f"Czy {description} — {entity.name}? Powiedz: potwierdzam lub anuluj.",
        reason="confirmation_required",
        **base,
    )


def selected_entities(plan, model):
    return tuple(model.entities[identifier] for identifier in plan.targets)

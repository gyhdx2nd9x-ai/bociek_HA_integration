"""Small, whole-sentence grammar for native HA capabilities; no model required."""

import re
from dataclasses import dataclass
from typing import Literal

from ..climate_presets import PRESET_ALIASES, PRESET_NAMES
from . import split_location, unsafe_for_fallback
from .normalize import has_foreign_letters, normalize
from .numbers import number


@dataclass(frozen=True)
class Capability:
    operation: str
    domain: str = ""
    name: str | None = None
    location: str | None = None
    value: int | None = None
    payload: str = ""
    day: int = 0
    kind: str = ""
    query: str = ""
    scope: Literal["", "house"] = ""


def parse_capability(text: str) -> Capability | None:
    if not 0 < len(text) <= 600:
        return None
    original = text.strip().rstrip(".!?")
    # Payload is data, never reparsed as a command. Keep accents and case.
    match = re.fullmatch(r"dodaj (.{1,120}) do listy (.{1,80})", original, re.I)
    if not match:
        match = re.fullmatch(r"dodaj (.{1,120}) do (zakupów|zakupow)", original, re.I)
    if match:
        name = normalize(match[2])
        return Capability(
            "todo_add",
            "todo",
            name=None if name == "zakupow" else name,
            payload=match[1],
            kind="shopping" if name == "zakupow" else "",
        )
    match = re.fullmatch(
        r"(ogłoś|oglos|zapytaj) (?:w|we|na) ([^:]{1,80}):\s*(.{1,250})", original, re.I
    )
    if not match:
        match = re.fullmatch(
            r"(ogłoś|oglos) (?:w|we|na) (.{1,80}?) (?:że|ze) (.{1,250})", original, re.I
        )
    if not match:
        match = re.fullmatch(r"(zapytaj) (?:w|we|na) (.{1,80}?) (czy .{1,245})", original, re.I)
    if match:
        return Capability(
            "ask" if normalize(match[1]) == "zapytaj" else "announce",
            "assist_satellite",
            location=normalize(match[2]),
            payload=match[3],
        )
    value = normalize(original)
    value = re.sub(r"^prosze ", "", value)
    if value in {"ktora godzina", "ktora jest godzina", "jaka jest godzina"}:
        return Capability("time")
    if value in {"jaki dzisiaj dzien", "jaki dzis dzien", "jaka jest data", "jaka dzisiaj data"}:
        return Capability("date")
    if value.startswith(("przelacz ", "ustaw wejscie ", "jakie wejscia ", "jakie wejscie ")):
        if not has_foreign_letters(text) and not unsafe_for_fallback(value):
            if inputs := _parse_media_inputs(value):
                return inputs
    # No stripping of unknown suffixes or compound/negated commands.
    media_name = None
    media_match = re.fullmatch(r"(.+) na odtwarzaczu (.+)", value)
    media_body = value
    if media_match:
        media_body, media_name = media_match.groups()
    body, location = split_location(media_body)
    if not media_name and value.startswith((
        "ustaw preset ", "ustaw tryb ", "wlacz tryb ", "wylacz preset",
        "jaki preset ", "jaki profil ", "jakie presety ",
    )):
        if preset := _parse_climate_presets(value):
            return None if has_foreign_letters(text) or unsafe_for_fallback(value) else preset
    if not media_name and any(word in value for word in ("wody", "woda", "bojler", "podgrzewacz")):
        if water := _parse_water_temperature(value):
            return None if has_foreign_letters(text) or unsafe_for_fallback(value) else water
    media = {
        "wstrzymaj muzyke": "media_pause",
        "zatrzymaj muzyke": "media_pause",
        "wznow muzyke": "media_play",
        "nastepny utwor": "media_next_track",
        "poprzedni utwor": "media_previous_track",
        "glosniej": "volume_up",
        "ciszej": "volume_down",
        "wycisz muzyke": "mute",
        "przywroc dzwiek": "unmute",
    }
    if body in media:
        return Capability(media[body], "media_player", name=media_name, location=location)
    match = re.fullmatch(r"ustaw glosnosc na (\d{1,3})\s*(?:%|procent)", body)
    if match:
        return Capability(
            "volume_set", "media_player", name=media_name, location=location, value=int(match[1])
        )
    if media_match:
        return None
    if "odkurzacz" in body or "sprzatanie" in body or "odkurzanie" in body:
        if vacuum := _parse_vacuum_control(body, location):
            return None if has_foreign_letters(text) or unsafe_for_fallback(value) else vacuum
    maintenance = {
        "czy wszystkie urzadzenia sa sprawne": "health",
        "czy wszystkie urzadzenia dzialaja": "health",
        "czy urzadzenia dzialaja poprawnie": "health",
        "czy jakies urzadzenie ma problem": "health",
        "czy jakies urzadzenia maja problem": "health",
        "czy sa jakies problemy z urzadzeniami": "health",
        "czy sa problemy z urzadzeniami": "health",
        "sprawdz stan urzadzen": "health",
        "sprawdz urzadzenia": "health",
        "czy trzeba gdzies wymienic baterie": "battery",
        "czy trzeba wymienic baterie": "battery",
        "gdzie trzeba wymienic baterie": "battery",
        "ktore urzadzenia maja slaba baterie": "battery",
        "czy sa slabe baterie": "battery",
        "czy jakas bateria jest slaba": "battery",
        "sprawdz baterie": "battery",
    }
    if body in maintenance:
        return Capability("maintenance", location=location, kind=maintenance[body])
    state_query = _parse_state_query(value)
    if state_query:
        return state_query
    if value.startswith(("czy ", "ktore ")) and re.search(r"\bgdzies\b|\bcalym domu\b", value):
        # A malformed global question must not fall through as a legacy Area alias.
        return None
    match = re.fullmatch(r"(czy|ktore) (wszystkie )?(okna|drzwi) sa (otwarte|zamkniete)", body)
    if match and not (match[1] == "ktore" and match[2]):
        # "Na klucz" describes the lock, not an area named "klucz".
        if location == "klucz":
            return None
        query = "open" if match[4] == "otwarte" else "closed"
        if match[1] == "ktore":
            query = "which_" + query
        elif match[2] and query == "open":
            query = "all_open"
        return Capability(
            "state",
            "binary_sensor",
            location=location,
            kind="window" if match[3] == "okna" else "door",
            query=query,
        )
    if body in {"ktore swiatla sa wlaczone", "czy swiatla sa wlaczone"}:
        return Capability("state", "light", location=location, kind="on")
    if body == "jaka jest wilgotnosc":
        return Capability("sensor", "sensor", location=location, kind="humidity")
    match = re.fullmatch(r"jaki (?:jest )?stan (.+)", body)
    if match:
        return Capability("state", name=match[1], location=location)
    if value in {
        "co jest na liscie zakupow",
        "co zostalo na liscie zakupow",
        "przeczytaj liste zakupow",
    }:
        return Capability("todo_read", "todo", kind="shopping")
    match = re.fullmatch(r"(?:przeczytaj liste|co jest na liscie) (.+)", value)
    if match:
        return Capability("todo_read", "todo", name=match[1])
    weather = _parse_weather(value)
    if weather:
        return weather
    match = re.fullmatch(r"co mam(?: (dzis|dzisiaj|jutro))? w kalendarzu(?: (.+))?", value)
    if match:
        return Capability("calendar", "calendar", name=match[2], day=int(match[1] == "jutro"))
    match = re.fullmatch(r"(?:uruchom|wlacz) (scene|skrypt|rutyne) (.+)", value)
    if match:
        return Capability("routine", "scene" if match[1] == "scene" else "script", name=match[2])
    if match := re.fullmatch(
        r"(uruchom automatyzacje|(?:nacisnij|wcisnij) przycisk) (.{1,120})",
        body,
    ):
        if has_foreign_letters(text) or unsafe_for_fallback(value):
            return None
        domain = "automation" if match[1] == "uruchom automatyzacje" else "button"
        return Capability("routine", domain, match[2], location)
    return None


def _parse_vacuum_control(body: str, location: str | None) -> Capability | None:
    if match := re.fullmatch(
        r"(?:co robi odkurzacz(?: (.{1,80}))?|czy odkurzacz(?: (.{1,80}?))? (?:pracuje|sprzata))",
        body,
    ):
        return Capability("vacuum_status", "vacuum", name=match[1] or match[2], location=location)
    if match := re.fullmatch(
        r"(wstrzymaj|zatrzymaj|przerwij|wznow) "
        r"(?:sprzatanie|odkurzanie|odkurzacz(?: (.{1,80}))?)",
        body,
    ):
        operation = {"wstrzymaj": "pause", "zatrzymaj": "stop", "przerwij": "stop",
                     "wznow": "resume"}[match[1]]
        return Capability("vacuum_control", "vacuum", match[2], location, query=operation)
    if match := re.fullmatch(
        r"(?:(?:odeslij|wyslij) odkurzacz(?: (.{1,80}?))?"
        r"|niech odkurzacz wroci) do (?:bazy|stacji|stacji dokujacej)",
        body,
    ):
        return Capability("vacuum_control", "vacuum", match[1], location, query="dock")
    return None


_WATER_SET = re.compile(
    r"ustaw (temperature (?:cieplej )?wody|bojler|podgrzewacz wody)"
    r"(?: (?:w|we|na) (.{1,80}?))? na (.{1,40}?) stop(?:ien|nie|ni)"
    r"(?: (?:w|we|na) (.{1,80}))?"
)


def _parse_water_temperature(value: str) -> Capability | None:
    if match := _WATER_SET.fullmatch(value):
        _, before, temperature, after = match.groups()
        degrees = number(temperature)
        if (before and after) or degrees is None or not degrees.is_integer():
            return None
        return Capability(
            "set_water_temperature", "water_heater", location=before or after, value=int(degrees),
        )

    body, location = split_location(value)
    if re.fullmatch(
        r"jaka (?:jest )?temperatura (?:cieplej )?wody|ile stopni ma (?:ciepla )?woda"
        r"|ile stopni ma (?:bojler|podgrzewacz wody)",
        body,
    ):
        return Capability("water_temperature", "water_heater", location=location, query="current")
    if re.fullmatch(
        r"na ile(?: stopni)? ustawion[ya] (?:jest )?(?:bojler|podgrzewacz wody|temperatura wody)",
        body,
    ):
        return Capability("water_temperature", "water_heater", location=location, query="target")
    return None


def _parse_climate_presets(value):
    query, _, named = value.partition(" na termostacie ")
    body, location = split_location(query)
    name, end_location = split_location(named)
    if len(name) > 80 or (location and end_location):
        return None
    target = {"name": name or None, "location": location or end_location}
    if body == "jakie presety ma termostat":
        return Capability("climate_presets", "climate", query="options", **target)
    if body in {"jaki preset ma termostat", "jaki profil ma termostat"}:
        return Capability("climate_presets", "climate", query="current", **target)
    if body == "wylacz preset":
        return Capability("set_preset_mode", "climate", payload="none", **target)
    if match := re.fullmatch(r"(ustaw preset|ustaw tryb|wlacz tryb) (.{1,80})", body):
        verb, mode = match.groups()
        if verb == "ustaw preset" or mode in PRESET_NAMES or mode in PRESET_ALIASES:
            return Capability("set_preset_mode", "climate", payload=mode, **target)
    return None


INPUT_QUESTIONS = {
    "jakie wejscia sa dostepne": ("", "options"),
    "jakie wejscia ma telewizor": ("tv", "options"),
    "jakie wejscie jest wybrane": ("", "current"),
}


def _split_input_room(value):
    match = re.fullmatch(r"(.+?) (?:w|we) (.{1,80})", value)
    return match.groups() if match else (value, None)


def _parse_media_inputs(value: str) -> Capability | None:
    if match := re.fullmatch(r"(?:przelacz|ustaw) (.{1,160}?) na (.{1,248})", value):
        target, before = _split_input_room(match[1])
        body, after = _split_input_room(match[2])
        if before and after:
            return None
        source, _, name = body.partition(" na odtwarzaczu ")
        if not 0 < len(source) <= 80 or len(name) > 80:
            return None
        if target in {"wejscie", "zrodlo", "odtwarzacz"}:
            name, kind = name or None, ""
        elif name:
            return None
        elif target in {"telewizor", "tv"}:
            name, kind = None, "tv"
        else:
            name, kind = target, ""
        return Capability(
            "select_source", "media_player", name, before or after, payload=source, kind=kind,
        )
    body, location = _split_input_room(value)
    question, _, name = body.partition(" na odtwarzaczu ")
    if len(name) <= 80 and (intent := INPUT_QUESTIONS.get(question)):
        kind, query = intent
        if kind and name:
            return None
        return Capability(
            "media_inputs", "media_player", name or None, location, kind=kind, query=query,
        )
    return None


def _parse_state_query(value: str) -> Capability | None:
    """One bounded read question; house scope is never inferred from 'all'."""
    if not value.startswith(("czy ", "ktore ")) or len(value) > 256 or len(value.split()) > 40:
        return None
    if value in {"czy gdzies swieci sie swiatlo", "czy gdzies swieca sie swiatla"}:
        return Capability("state", "light", kind="on", query="any_on", scope="house")
    scope: Literal["", "house"] = ""
    suffix = " w calym domu"
    if value.endswith(suffix):
        value, scope = value[: -len(suffix)], "house"
    body, location = split_location(value)
    front = re.fullmatch(
        r"czy (?P<preposition>w|we|na) (?P<location>.{1,80}?) "
        r"(?P<question>swieci sie swiatlo|swieca sie swiatla)",
        value,
    )
    if front:
        body = "czy " + front["question"]
        location = front["location"]
        if front["preposition"] == "w" and location == "calym domu":
            if scope:
                return None
            scope, location = "house", None
    if scope and location is not None:
        return None
    if location is not None and (
        len(location) > 80
        or re.search(
            r"\b(nie|nigdy|jezeli|jesli|potem|pozniej|jutro|oprocz|bez|oraz|ale|lub|i|"
            r"zamiast|jednak|tylko|gdzies)\b|\bcalym domu\b",
            location,
        )
    ):
        return None
    light_queries = {
        "czy swieci sie swiatlo": "any_on",
        "czy swieca sie swiatla": "any_on",
        "czy jakies swiatla sa wlaczone": "any_on",
        "czy wszystkie swiatla sa wylaczone": "all_off",
    }
    query = light_queries.get(body)
    if not query and (scope or front):
        # Existing unscoped questions retain their legacy, empty query slot.
        query = {
            "czy swiatla sa wlaczone": "any_on",
            "ktore swiatla sa wlaczone": "which_on",
        }.get(body)
    if query:
        return Capability("state", "light", location=location, kind="on", query=query, scope=scope)
    if scope:
        match = re.fullmatch(r"(czy|ktore) (wszystkie )?(okna|drzwi) sa (otwarte|zamkniete)", body)
        if match and not (match[1] == "ktore" and match[2]):
            query = "open" if match[4] == "otwarte" else "closed"
            if match[1] == "ktore":
                query = "which_" + query
            elif match[2] and query == "open":
                query = "all_open"
            return Capability(
                "state",
                "binary_sensor",
                kind="window" if match[3] == "okna" else "door",
                query=query,
                scope=scope,
            )
    return None


def _parse_weather(value: str) -> Capability | None:
    """Allow Polish word order while consuming the entire weather question."""
    current = re.fullmatch(
        r"jaka (?:jest )?(?:teraz|w tej chwili|w tym momencie) pogoda"
        r"|jaka (?:jest )?pogoda (?:teraz|w tej chwili|w tym momencie)",
        value,
    )
    if current:
        return Capability("weather", "weather", kind="current")
    if re.fullmatch(
        r"(?:kiedy|o ktorej) przestanie padac(?: deszcz)?|do ktorej bedzie padac", value
    ):
        return Capability("weather", "weather", kind="rain_end")
    day = r"(?P<day>dzis|dzisiaj|jutro)"
    for pattern in (
        rf"jaka (?:(?P<tense>jest|bedzie) )?pogoda(?: {day})?",
        rf"jaka (?:(?P<tense>jest|bedzie) )?{day} pogoda",
        rf"jaka {day} (?P<tense>jest|bedzie) pogoda",
        rf"jaka pogoda (?P<tense>jest|bedzie)(?: {day})?",
        rf"jaka mamy pogode(?: {day})?",
        rf"jaka mamy {day} pogode",
        rf"jaka {day} mamy pogode",
    ):
        match = re.fullmatch(pattern, value)
        if match:
            slots = match.groupdict()
            tomorrow = slots.get("day") == "jutro"
            future = tomorrow or slots.get("tense") == "bedzie"
            return Capability("forecast" if future else "weather", "weather", day=int(tomorrow))
    for pattern in (
        rf"czy bedzie padac(?: {day})?",
        rf"czy {day} bedzie padac",
        rf"czy bedzie {day} padac",
    ):
        match = re.fullmatch(pattern, value)
        if match:
            return Capability("forecast", "weather", day=int(match["day"] == "jutro"))
    return None

"""The Kiosk Satellite screen controls published through the HA ESPHome device."""

import re

from .types import Action, Proposal

# ESPHome splits the advertised project kiosk_satellite.bluetooth_proxy into
# manufacturer and model. Names here are original registry names, not aliases.
PROJECT = ("kiosk_satellite", "bluetooth_proxy")
CONTROLS = {
    ("light", "Screen"): "kiosk_screen",
    ("switch", "Now Playing"): "kiosk_playing",
    ("select", "Calendar view"): "kiosk_calendar",
    ("select", "Dashboard view"): "kiosk_dashboard",
}
CONTROL_DOMAINS = {role: domain for (domain, _), role in CONTROLS.items()}
SELECT_CONTROLS = frozenset(role for role, domain in CONTROL_DOMAINS.items() if domain == "select")
CALENDAR_VIEW_NAMES = {
    "Day": "kalendarz",
    "Week": "widok tygodnia",
    "Month": "widok miesiąca",
    "Schedule": "listę wydarzeń",
}
PHRASES = {
    "wlacz ekran": ("kiosk_screen", "on"),
    "wylacz ekran": ("kiosk_screen", "off"),
    "zgas ekran": ("kiosk_screen", "off"),
    "pokaz co gra": ("kiosk_playing", "on"),
    "zamknij widok odtwarzania": ("kiosk_playing", "off"),
    "pokaz kalendarz": ("kiosk_calendar", "Day"),
    "pokaz mi kalendarz": ("kiosk_calendar", "Day"),
    "otworz kalendarz": ("kiosk_calendar", "Day"),
    "zamknij kalendarz": ("kiosk_calendar", "Closed"),
    "pokaz widok dnia": ("kiosk_calendar", "Day"),
    "pokaz widok tygodnia": ("kiosk_calendar", "Week"),
    "pokaz kalendarz tygodniowy": ("kiosk_calendar", "Week"),
    "pokaz widok miesiaca": ("kiosk_calendar", "Month"),
    "pokaz kalendarz miesieczny": ("kiosk_calendar", "Month"),
    "pokaz liste wydarzen na ekranie": ("kiosk_calendar", "Schedule"),
}
ROOM_SUFFIX = re.compile(r"(.+?) (?:w|we) (.+)")
DASHBOARD_COMMAND = re.compile(r"pokaz (?:mi )?pulpit(?: (.+))?")
DASHBOARD_ROUTE = re.compile(r"([a-zA-Z0-9_-]+)/([a-zA-Z0-9_-]+)")
SCREEN_BRIGHTNESS = re.compile(
    r"(?:ustaw (?:ekran|jasnosc ekranu)|(?:przyciemnij|sciemnij|rozjasnij) ekran)"
    r"(?: (?:w|we|na) (.{1,80}?))? (?:na|do) (.{1,40}?)\s*(?:%|procent|proc)"
    r"(?: (?:w|we|na) (.{1,80}))?"
)


def parse_kiosk(value):
    """Accept complete display commands and an optional explicit room."""
    if match := SCREEN_BRIGHTNESS.fullmatch(value):
        from .nlu.numbers import number

        before, amount, after = match.groups()
        brightness = number(amount)
        if (before and after) or brightness is None:
            return None
        return Proposal(
            Action.KIOSK, "kiosk_screen", location=before or after,
            mode="brightness", value=brightness,
        )
    location = None
    if match := ROOM_SUFFIX.fullmatch(value):
        value, location = match.groups()
    if match := DASHBOARD_COMMAND.fullmatch(value):
        return Proposal(Action.KIOSK, "kiosk_dashboard", name=match[1], location=location)
    if choice := PHRASES.get(value):
        kind, mode = choice
        return Proposal(Action.KIOSK, kind, location=location, mode=mode)
    return None


def dashboard_options(entity, spoken_name):
    """Match actual HA dashboard routes. Prefer a full path over a short view name."""
    from .nlu.normalize import normalize

    options = entity.attributes.get("options")
    if not spoken_name or not isinstance(options, (list, tuple)):
        return ()

    def key(value):
        return normalize(re.sub(r"[-_/]", " ", value))

    requested = key(spoken_name)
    exact, dashboards, views = [], {}, []
    for option in options:
        if not isinstance(option, str) or not (match := DASHBOARD_ROUTE.fullmatch(option)):
            continue
        dashboard, view = match.groups()
        if dashboard.casefold() == "local":
            continue
        if key(option) == requested:
            exact.append(option)
        if key(dashboard) == requested:
            # Upstream reports each dashboard's views in display order.
            dashboards.setdefault(dashboard, option)
        if key(view) == requested:
            views.append(option)
    return tuple(dict.fromkeys(exact or dashboards.values() or views))


def control_call(entity, proposal):
    if (
        entity.kiosk_control != proposal.kind or entity.members
        or entity.domain != CONTROL_DOMAINS.get(proposal.kind)
    ):
        return None
    if entity.domain == "select" and proposal.kind == "kiosk_calendar":
        options = entity.attributes.get("options")
        if (
            (proposal.mode == "Closed" or proposal.mode in CALENDAR_VIEW_NAMES)
            and isinstance(options, (list, tuple))
            and proposal.mode in options
        ):
            return "select_option", {"option": proposal.mode}
    if proposal.kind == "kiosk_dashboard":
        matches = dashboard_options(entity, proposal.name)
        if len(matches) == 1:
            return "select_option", {"option": matches[0]}
    if proposal.kind == "kiosk_screen" and proposal.mode == "brightness":
        modes = entity.attributes.get("supported_color_modes")
        value = proposal.value
        if (
            isinstance(modes, (list, tuple, set, frozenset)) and "brightness" in modes
            and type(value) in (int, float) and 0 <= value <= 100
        ):
            return ("turn_on", {"brightness_pct": value}) if value else ("turn_off", {})
        return None
    if entity.domain in {"light", "switch"} and proposal.mode in {"on", "off"}:
        return "turn_on" if proposal.mode == "on" else "turn_off", {}
    return None


def confirmation_prompt(proposal, name):
    if proposal.kind == "kiosk_dashboard":
        return f"Pokazać pulpit „{proposal.name}” na ekranie „{name}”?"
    if proposal.kind == "kiosk_calendar":
        operation = (
            "Zamknąć kalendarz" if proposal.mode == "Closed"
            else f"Pokazać {CALENDAR_VIEW_NAMES.get(proposal.mode, 'kalendarz')}"
        )
        return f"{operation} na „{name}”?"
    if proposal.kind == "kiosk_playing":
        operation = "Pokazać" if proposal.mode == "on" else "Zamknąć"
        return f"{operation} widok odtwarzania na „{name}”?"
    if proposal.mode == "brightness" and proposal.value:
        return f"Ustawić jasność ekranu „{name}” na {proposal.value:g} procent?"
    operation = "Włączyć" if proposal.mode == "on" else "Wyłączyć"
    return f"{operation} ekran „{name}”?"

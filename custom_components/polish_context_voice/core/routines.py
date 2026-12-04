"""Native service contracts for explicitly approved routines."""

BUTTON_DOMAINS = frozenset({"button", "input_button"})
ROUTINE_SERVICES = {
    "scene": "turn_on",
    "script": "turn_on",
    "automation": "trigger",
    **dict.fromkeys(BUTTON_DOMAINS, "press"),
}
BUTTON_BLOCKED_CLASSES = frozenset({"restart", "update"})
_TIMESTAMP_DOMAINS = BUTTON_DOMAINS | {"scene"}


def state_available(domain, state):
    # HA exposes a timestamp only after the first press or activation.
    return state not in {None, "unavailable"} and (
        state != "unknown" or domain in _TIMESTAMP_DOMAINS
    )

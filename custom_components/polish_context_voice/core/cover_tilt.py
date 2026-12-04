"""Plan slat movement independently of raising or lowering the cover."""

# Values from HA CoverEntityFeature. Keep the core runnable without HA.
OPEN_TILT = 16
CLOSE_TILT = 32
SET_TILT_POSITION = 128
TILT_FEATURES = OPEN_TILT | CLOSE_TILT | SET_TILT_POSITION
NATIVE_TILT = {
    "open": (OPEN_TILT, "open_cover_tilt"),
    "close": (CLOSE_TILT, "close_cover_tilt"),
}


def tilt_call(attributes, mode, value):
    """Prefer the device's open/close action and use HA's positions for set-only devices."""
    if not isinstance(features := attributes.get("supported_features"), int):
        return None
    if mode in NATIVE_TILT:
        feature, service = NATIVE_TILT[mode]
        if features & feature:
            return service, {}
    if not features & SET_TILT_POSITION:
        return None
    if mode == "open":
        value = attributes.get("open_tilt_position")
    elif mode == "close":
        closed = attributes.get("closed_tilt_positions")
        if not isinstance(closed, (list, tuple)) or tuple(closed) not in (
            (0,), (100,), (0, 100), (100, 0),
        ):
            return None
        current = attributes.get("current_tilt_position")
        value = current if current in closed else closed[0]
    elif mode != "position":
        return None
    if type(value) not in (int, float) or not 0 <= value <= 100 or value != int(value):
        return None
    return "set_cover_tilt_position", {"tilt_position": int(value)}

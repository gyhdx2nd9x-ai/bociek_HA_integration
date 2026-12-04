"""Polish names for native climate presets and runtime capability checks."""

from .nlu.normalize import normalize

PRESET_MODE = 16
PRESET_NAMES = {
    "none": "bez presetu",
    "eco": "eco",
    "away": "poza domem",
    "boost": "szybkie grzanie",
    "comfort": "komfortowy",
    "home": "domowy",
    "sleep": "nocny",
    "activity": "aktywność",
}
PRESET_ALIASES = {normalize(name): key for key, name in PRESET_NAMES.items()} | {
    "ekonomiczny": "eco",
    "nieobecnosc": "away",
    "komfort": "comfort",
}


def preset_options(attributes):
    features = attributes.get("supported_features")
    if not isinstance(features, int) or not features & PRESET_MODE:
        return ()
    values = attributes.get("preset_modes")
    if not isinstance(values, (list, tuple)):
        return ()
    return tuple(dict.fromkeys(value for value in values if isinstance(value, str) and value))


def match_presets(options, name):
    matches = tuple(mode for mode in options if normalize(mode) == name)
    if matches:
        return matches
    canonical = PRESET_ALIASES.get(name)
    return tuple(mode for mode in options if normalize(mode) == canonical)

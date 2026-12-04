"""Use HA's light modes and Kelvin limits to plan a color change."""

from .types import Action

COLOR_ACTIONS = frozenset({Action.LIGHT_COLOR, Action.LIGHT_WHITE})
COLOR_MODES = frozenset({"hs", "xy", "rgb", "rgbw", "rgbww"})
HA_COLORS = {
    "czerwono": "red",
    "zielono": "green",
    "niebiesko": "blue",
    "zolto": "yellow",
    "pomaranczowo": "orange",
    "fioletowo": "purple",
    "rozowo": "pink",
}
WHITE_KELVIN = {"ciepla biel": 2700, "neutralna biel": 4000, "chlodna biel": 5000}
SUPPORTED_COLOR_NAMES = frozenset(HA_COLORS.values())


def color_error(attributes, data):
    """Check a canonical light.turn_on payload against the current capability."""
    modes = attributes.get("supported_color_modes")
    if not isinstance(modes, (list, tuple, set, frozenset)):
        modes = ()
    if "color_name" in data:
        if data["color_name"] not in SUPPORTED_COLOR_NAMES or COLOR_MODES.isdisjoint(modes):
            return "capability", "To światło nie obsługuje kolorów."
        return None
    if "color_temp" not in modes:
        return "capability", "To światło nie ma regulacji barwy bieli."
    value = data.get("color_temp_kelvin")
    lower, upper = (attributes.get(f"{end}_color_temp_kelvin") for end in ("min", "max"))
    if type(lower) is not int or type(upper) is not int or not 0 < lower <= upper:
        return "capability", "Brakuje zakresu barwy bieli tej lampy."
    if type(value) is not int or not lower <= value <= upper:
        return "range", f"Ta lampa obsługuje od {lower} do {upper} kelwinów."
    return None

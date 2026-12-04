"""Temperature contract for Home Assistant water heaters."""

from .speech import number, temperature_speech

TARGET_TEMPERATURE = 1


def heater_temperature(value, unit, *, to_celsius=False):
    if not number(value):
        return None
    if unit == "°C":
        return value
    if unit == "°F":
        return (value - 32) * 5 / 9 if to_celsius else value * 9 / 5 + 32
    return None


def supports_target_temperature(attributes):
    features = attributes.get("supported_features")
    return isinstance(features, int) and bool(features & TARGET_TEMPERATURE)


def target_in_range(attributes, value):
    minimum, maximum = attributes.get("min_temp"), attributes.get("max_temp")
    return number(value) and number(minimum) and number(maximum) and minimum <= value <= maximum


def water_temperature_speech(attributes, query):
    key = "temperature" if query == "target" else "current_temperature"
    value = heater_temperature(
        attributes.get(key), attributes.get("temperature_unit"), to_celsius=True,
    )
    spoken = temperature_speech(value, "°C")
    if query == "target":
        return (
            f"Woda jest ustawiona na {spoken}." if spoken
            else "Nie mam nastawy temperatury wody."
        )
    return f"Woda ma {spoken}." if spoken else "Nie mam aktualnego odczytu temperatury wody."

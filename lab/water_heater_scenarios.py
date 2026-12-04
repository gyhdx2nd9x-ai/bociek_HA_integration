"""Voice and preview checks through HA's native water heater platform."""

from homeassistant.components.homeassistant import exposed_entities
from homeassistant.components.water_heater import WaterHeaterEntity, WaterHeaterEntityFeature
from homeassistant.const import UnitOfTemperature
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component


class LabWaterHeater(WaterHeaterEntity):
    _attr_name = "Bojler testowy"
    _attr_unique_id = "pcv_water_heater"
    _attr_should_poll = False
    _attr_current_operation = "eco"
    _attr_native_temperature_unit = UnitOfTemperature.FAHRENHEIT
    _attr_min_temp = 95
    _attr_max_temp = 140
    _attr_native_current_temperature = 111
    _attr_native_target_temperature = 118.4
    _attr_supported_features = WaterHeaterEntityFeature.TARGET_TEMPERATURE

    def __init__(self):
        self.temperature_changes = []

    async def async_set_temperature(self, **kwargs):
        self._attr_native_target_temperature = kwargs["temperature"]
        self.temperature_changes.append(kwargs["temperature"])
        self.async_write_ha_state()


async def exercise_water_heater(hass, fixture, client, agent, report, case):
    assert await async_setup_component(hass, "water_heater", {})
    heater = LabWaterHeater()
    await hass.data["water_heater"].async_add_entities([heater])
    registry = er.async_get(hass)
    registry.async_update_entity(heater.entity_id, area_id="kitchen")
    exposed_entities.async_expose_entity(hass, "conversation", heater.entity_id, True)
    await hass.async_block_till_done()

    async def voice(text, **kwargs):
        answer = await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=fixture["satellite"], **kwargs,
        )
        await hass.async_block_till_done()
        return answer

    def speech(result):
        return result["response"]["speech"]["plain"]["speech"]

    try:
        with case(report, "water_heater_reads_current_and_target_temperatures"):
            assert speech(await voice("Ile stopni ma ciepła woda?")) == "Woda ma około 44 stopni."
            assert speech(await voice("Na ile stopni ustawiony jest bojler?")) == (
                "Woda jest ustawiona na około 48 stopni."
            )
            assert not heater.temperature_changes

        with case(report, "water_heater_preview_and_confirmed_native_set_temperature"):
            text = "Ustaw temperaturę wody w kuchni na 50 stopni"
            result = await client.call(
                "polish_context_voice/process", text=text, dry_run=True,
                satellite_id=fixture["satellite"],
            )
            assert result["status"] == "dry_run" and not heater.temperature_changes, result
            assert result["targets"] == [heater.entity_id], result
            assert result["calls"][0]["data"] == {"temperature": 50}, result
            question = await voice(text)
            assert question["continue_conversation"] and not heater.temperature_changes, question
            answer = await voice("Tak", conversation_id=question["conversation_id"])
            assert answer["response"]["response_type"] == "action_done", answer
            assert heater.temperature_changes == [122]  # Provider uses °F; HA receives °C.

        with case(report, "water_heater_explicit_room_and_changed_limits_prevent_execution"):
            result = await voice("Ustaw bojler na 55 stopni w salonie")
            assert not result["continue_conversation"]
            question = await voice("Ustaw bojler na 55 stopni")
            assert question["continue_conversation"], question
            heater._attr_max_temp = 125
            heater.async_write_ha_state()
            await hass.async_block_till_done()
            answer = await voice("Tak", conversation_id=question["conversation_id"])
            assert answer["response"]["response_type"] == "error", answer
            assert heater.temperature_changes == [122]
            heater._attr_available = False
            heater.async_write_ha_state()
            await hass.async_block_till_done()
            result = await voice("Ustaw bojler na 45 stopni w kuchni")
            assert speech(result) == "Nie mogę ci z tym pomóc.", result
            assert heater.temperature_changes == [122]
    finally:
        await heater.async_remove(force_remove=True)
        await hass.async_block_till_done()

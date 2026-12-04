"""Real Home Assistant climate and humidity services with local virtual devices."""

from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.components.homeassistant import exposed_entities
from homeassistant.components.humidifier import HumidifierDeviceClass, HumidifierEntity
from homeassistant.const import UnitOfTemperature
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component


class LabThermostat(ClimateEntity):
    _attr_should_poll = False
    _attr_hvac_mode = HVACMode.OFF
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(self, room, modes, presets):
        self._attr_name = f"Lab Thermostat {room}"
        self._attr_unique_id = f"pcv_thermostat_{room}"
        self._attr_hvac_modes = modes
        self._attr_supported_features = ClimateEntityFeature.PRESET_MODE
        self._attr_preset_modes = presets
        self._attr_preset_mode = "none"
        self.preset_changes = []

    async def async_set_preset_mode(self, preset_mode):
        self._attr_preset_mode = preset_mode
        self.preset_changes.append(preset_mode)
        self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode):
        self._attr_hvac_mode = hvac_mode
        self.async_write_ha_state()


class LabHumidityDevice(HumidifierEntity):
    _attr_should_poll = False
    _attr_min_humidity = 25
    _attr_max_humidity = 70
    _attr_target_humidity = 45

    def __init__(self, device_class):
        self._attr_name = f"Lab {device_class}"
        self._attr_unique_id = f"pcv_{device_class}"
        self._attr_device_class = device_class
        self._attr_is_on = False

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self.async_write_ha_state()

    async def async_set_humidity(self, humidity):
        self._attr_target_humidity = humidity
        self.async_write_ha_state()


async def exercise_room_comfort(hass, fixture, client, agent, report, case):
    assert await async_setup_component(hass, "climate", {})
    assert await async_setup_component(hass, "humidifier", {})
    salon = LabThermostat("salon", [HVACMode.OFF, HVACMode.HEAT], ["none", "eco"])
    kitchen = LabThermostat("kuchnia", [HVACMode.OFF, HVACMode.COOL], ["none", "sleep"])
    humidifier = LabHumidityDevice(HumidifierDeviceClass.HUMIDIFIER)
    dryer = LabHumidityDevice(HumidifierDeviceClass.DEHUMIDIFIER)
    await hass.data["climate"].async_add_entities([salon, kitchen])
    await hass.data["humidifier"].async_add_entities([humidifier, dryer])
    registry = er.async_get(hass)
    devices = (salon, kitchen, humidifier, dryer)
    for entity in devices:
        registry.async_update_entity(
            entity.entity_id, area_id="kitchen" if entity is kitchen else "living_room",
        )
        exposed_entities.async_expose_entity(hass, "conversation", entity.entity_id, True)
    registry.async_update_entity(kitchen.entity_id, aliases={"kuchenny"})
    await hass.async_block_till_done()

    async def voice(text, **kwargs):
        answer = await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=fixture["satellite"], **kwargs,
        )
        await hass.async_block_till_done()
        return answer

    async def confirm(text):
        question = await voice(text)
        assert question["continue_conversation"], question
        answer = await voice("Tak", conversation_id=question["conversation_id"])
        assert answer["response"]["response_type"] == "action_done", answer
        return {target["id"] for target in answer["response"]["data"]["success"]}

    try:
        with case(report, "comfort_climate_explicit_room_overrides_satellite"):
            assert await confirm("Ustaw tryb chłodzenia w kuchni") == {kitchen.entity_id}
            assert hass.states.is_state(kitchen.entity_id, HVACMode.COOL)
            assert hass.states.is_state(salon.entity_id, HVACMode.OFF)
            assert await confirm("Włącz ogrzewanie") == {salon.entity_id}
            assert hass.states.is_state(salon.entity_id, HVACMode.HEAT)

        with case(report, "comfort_presets_choose_room_and_native_confirmed_service"):
            result = await client.call(
                "polish_context_voice/process", text="Włącz tryb nocny w kuchni",
                dry_run=True, satellite_id=fixture["satellite"],
            )
            assert result["status"] == "dry_run" and not kitchen.preset_changes, result
            assert result["targets"] == [kitchen.entity_id], result
            assert result["calls"][0]["data"] == {"preset_mode": "sleep"}, result
            assert await confirm("Włącz tryb nocny na termostacie Kuchenny w kuchni") == {
                kitchen.entity_id,
            }
            assert await confirm("Włącz tryb eco") == {salon.entity_id}
            assert salon.preset_changes == ["eco"] and kitchen.preset_changes == ["sleep"]
            assert hass.states.is_state(kitchen.entity_id, HVACMode.COOL)
            assert hass.states.is_state(salon.entity_id, HVACMode.HEAT)

        with case(report, "comfort_presets_can_be_read_and_reject_stale_or_unchanged_values"):
            result = await voice("Jakie presety ma termostat w kuchni?")
            assert result["response"]["speech"]["plain"]["speech"] == (
                "Dostępne tryby to bez presetu, nocny."
            )
            result = await voice("Jaki profil ma termostat?")
            assert result["response"]["speech"]["plain"]["speech"] == "Ustawiony tryb to eco."
            result = await voice("Włącz tryb eco")
            assert result["response"]["speech"]["plain"]["speech"] == "Ten tryb jest już ustawiony."
            assert await confirm("Wyłącz preset w kuchni") == {kitchen.entity_id}
            assert kitchen.preset_changes == ["sleep", "none"]
            question = await voice("Włącz tryb nocny w kuchni")
            assert question["continue_conversation"], question
            kitchen._attr_preset_modes = ["none"]
            kitchen.async_write_ha_state()
            await hass.async_block_till_done()
            result = await voice("Tak", conversation_id=question["conversation_id"])
            assert result["response"]["response_type"] == "error", result
            assert kitchen.preset_changes == ["sleep", "none"] and salon.preset_changes == ["eco"]

        with case(report, "comfort_humidifier_and_dehumidifier_keep_distinct_targets"):
            assert await confirm("Włącz osuszacz") == {dryer.entity_id}
            assert hass.states.is_state(dryer.entity_id, "on")
            assert hass.states.is_state(humidifier.entity_id, "off")
            assert await confirm("Ustaw nawilżacz na 55 procent") == {humidifier.entity_id}
            assert hass.states.get(humidifier.entity_id).attributes["humidity"] == 55
            assert hass.states.get(dryer.entity_id).attributes["humidity"] == 45
            assert await confirm("Wyłącz osuszacz") == {dryer.entity_id}
            assert hass.states.is_state(dryer.entity_id, "off")

        with case(report, "comfort_unavailable_modes_and_invalid_humidity_have_no_action"):
            for text in ("Ustaw tryb chłodzenia", "Ustaw nawilżacz na 95 procent"):
                result = await voice(text)
                assert not result["continue_conversation"], result
                assert result["response"]["response_type"] == "error", result
            assert hass.states.is_state(salon.entity_id, HVACMode.HEAT)
            assert hass.states.get(humidifier.entity_id).attributes["humidity"] == 55
    finally:
        for entity in devices:
            exposed_entities.async_expose_entity(hass, "conversation", entity.entity_id, False)
            await entity.async_remove()
            registry.async_remove(entity.entity_id)
        await hass.async_block_till_done()

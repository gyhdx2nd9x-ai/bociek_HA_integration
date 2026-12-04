"""Exercise built-in HA light services with color, Kelvin and virtual lights."""

from homeassistant.components.homeassistant import exposed_entities
from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.helpers import entity_registry as er


class LabColorLight(LightEntity):
    _attr_should_poll = False
    _attr_is_on = False
    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.COLOR_TEMP}
    _attr_color_mode = ColorMode.RGB
    _attr_rgb_color = (0, 0, 255)
    _attr_min_color_temp_kelvin = 2200
    _attr_max_color_temp_kelvin = 5200

    def __init__(self, room):
        self._attr_name = f"Lab Color {room}"
        self._attr_unique_id = f"pcv_lab_color_{room}"
        self.changes = []

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        if rgb := kwargs.get("rgb_color"):
            self._attr_color_mode = ColorMode.RGB
            self._attr_rgb_color = rgb
            self.changes.append(tuple(rgb))
        if kelvin := kwargs.get("color_temp_kelvin"):
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_color_temp_kelvin = kelvin
            self.changes.append(kelvin)
        self.async_write_ha_state()


async def exercise_light_color(hass, fixture, client, agent, report, case):
    registry = er.async_get(hass)
    salon = LabColorLight("salon")
    kitchen = LabColorLight("kitchen")
    await hass.data["light"].async_add_entities([salon, kitchen])

    async def voice(text, **kwargs):
        return await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=fixture["satellite"], **kwargs,
        )

    try:
        for light, area in ((salon, "living_room"), (kitchen, "kitchen")):
            registry.async_update_entity(light.entity_id, area_id=area, aliases={"lampka testowa"})
            exposed_entities.async_expose_entity(hass, "conversation", light.entity_id, True)
        await hass.async_block_till_done()

        with case(report, "light_color_exact_room_and_ha_converts_color_names"):
            shadow = await client.call(
                "polish_context_voice/process", text="Ustaw lampkę testową na czerwono w kuchni",
                dry_run=True, satellite_id=fixture["satellite"],
            )
            assert shadow["targets"] == [kitchen.entity_id], shadow
            assert shadow["status"] == "dry_run", shadow
            assert not salon.changes and not kitchen.changes
            answer = await voice("Ustaw lampkę testową na czerwono w kuchni")
            assert answer["response"]["response_type"] == "action_done", answer
            assert kitchen.changes == [(255, 0, 0)] and not salon.changes

        with case(report, "light_white_uses_room_and_revalidates_kelvin_limit"):
            answer = await voice("Ustaw lampkę testową na ciepłą biel")
            assert answer["response"]["response_type"] == "action_done", answer
            assert salon.changes == [2700] and kitchen.changes == [(255, 0, 0)]
            denied = await voice("Ustaw lampkę testową na 7000 kelwinów")
            assert denied["response"]["response_type"] == "error", denied
            assert "od 2200 do 5200 kelwinów" in denied["response"]["speech"]["plain"]["speech"]
            assert salon.changes == [2700]
    finally:
        for light in (salon, kitchen):
            exposed_entities.async_expose_entity(hass, "conversation", light.entity_id, False)
            await light.async_remove()
            registry.async_remove(light.entity_id)
        await hass.async_block_till_done()

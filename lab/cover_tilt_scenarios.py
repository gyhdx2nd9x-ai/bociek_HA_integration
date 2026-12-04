"""Exercise native HA 2026.12 tilt metadata with virtual blinds."""

from homeassistant.components.cover import CoverDeviceClass, CoverEntity, CoverEntityFeature
from homeassistant.components.homeassistant import exposed_entities
from homeassistant.helpers import entity_registry as er


class LabSlats(CoverEntity):
    _attr_should_poll = False
    _attr_device_class = CoverDeviceClass.BLIND
    _attr_supported_features = CoverEntityFeature.SET_TILT_POSITION
    _attr_is_closed = False
    _attr_current_cover_position = 65
    # HA 2026.12 derives the positions for these angles.
    _attr_tilt_start_angle = -90
    _attr_tilt_end_angle = 90

    def __init__(self, room):
        self._attr_name = f"Lab Slats {room}"
        self._attr_unique_id = f"pcv_lab_slats_{room}"
        self._attr_current_cover_tilt_position = 100
        self.operations = []

    async def async_set_cover_tilt_position(self, **kwargs):
        value = kwargs["tilt_position"]
        self.operations.append(value)
        self._attr_current_cover_tilt_position = value
        self.async_write_ha_state()


async def exercise_cover_tilt(hass, fixture, client, agent, report, case):
    salon = LabSlats("salon")
    kitchen = LabSlats("kitchen")
    await hass.data["cover"].async_add_entities([salon, kitchen])
    registry = er.async_get(hass)
    for blind, area in ((salon, "living_room"), (kitchen, "kitchen")):
        registry.async_update_entity(blind.entity_id, area_id=area)
        exposed_entities.async_expose_entity(hass, "conversation", blind.entity_id, True)
    await hass.async_block_till_done()

    async def voice(text, **kwargs):
        return await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=fixture["satellite"], **kwargs,
        )

    async def confirm(text):
        question = await voice(text)
        assert question["continue_conversation"], question
        before = (list(salon.operations), list(kitchen.operations))
        answer = await voice("Tak", conversation_id=question["conversation_id"])
        assert answer["response"]["response_type"] == "action_done", answer
        assert sum(map(len, before)) + 1 == len(salon.operations) + len(kitchen.operations)

    try:
        with case(report, "cover_tilt_uses_ha_2026_12_metadata_and_spoken_room"):
            attributes = hass.states.get(kitchen.entity_id).attributes
            assert attributes["open_tilt_position"] == 50
            assert attributes["closed_tilt_positions"] == [0, 100]
            plan = await client.call(
                "polish_context_voice/process", text="Otwórz lamele w kuchni", dry_run=True,
                satellite_id=fixture["satellite"],
            )
            assert plan["status"] == "confirm" and not salon.operations and not kitchen.operations
            assert plan["targets"] == [kitchen.entity_id] and plan["calls"][0]["data"] == {
                "tilt_position": 50,
            }
            await confirm("Otwórz lamele w kuchni")
            assert kitchen.operations == [50] and not salon.operations
            assert kitchen.current_cover_position == salon.current_cover_position == 65

        with case(report, "cover_tilt_local_numeric_and_close_do_not_raise_the_cover"):
            await confirm("Ustaw lamele na 35 procent")
            await confirm("Zamknij lamele")
            assert salon.operations == [35, 0] and kitchen.operations == [50]
            assert salon.current_cover_position == kitchen.current_cover_position == 65
    finally:
        for blind in (salon, kitchen):
            exposed_entities.async_expose_entity(hass, "conversation", blind.entity_id, False)
            await blind.async_remove()
            registry.async_remove(blind.entity_id)
        await hass.async_block_till_done()

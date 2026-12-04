"""Native HA source selection, tested with independent virtual players."""

from homeassistant.components.homeassistant import exposed_entities
from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.helpers import entity_registry as er


class LabInputPlayer(MediaPlayerEntity):
    _attr_should_poll = False
    _attr_state = MediaPlayerState.PLAYING
    _attr_supported_features = MediaPlayerEntityFeature.SELECT_SOURCE
    _attr_source = "TV"

    def __init__(self, label, device_class, source):
        self._attr_name = label
        self._attr_unique_id = f"pcv_{label.lower().replace(' ', '_')}"
        self._attr_device_class = device_class
        self._attr_source_list = ["TV", source]
        self.changes = []

    async def async_select_source(self, source):
        self._attr_source = source
        self.changes.append(source)
        self.async_write_ha_state()


async def exercise_media_inputs(hass, entry, fixture, client, agent, report, case):
    runtime = hass.data["polish_context_voice"][entry.entry_id]
    settings = runtime.music_settings
    registry = er.async_get(hass)
    tv = LabInputPlayer("Lab Television", MediaPlayerDeviceClass.TV, "HDMI-1")
    bar = LabInputPlayer("Lab Soundbar", MediaPlayerDeviceClass.RECEIVER, "HDMI 2")
    await hass.data["media_player"].async_add_entities([tv, bar])

    async def voice(text, **kwargs):
        return await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=fixture["satellite"], **kwargs,
        )

    try:
        for player, area, name in (
            (tv, "living_room", "telewizor"), (bar, "kitchen", "soundbar"),
        ):
            registry.async_update_entity(player.entity_id, area_id=area, aliases={name})
            exposed_entities.async_expose_entity(hass, "conversation", player.entity_id, True)
        runtime.music_settings = {
            **settings,
            "music_rooms": {"living_room": {"player": tv.entity_id, "default_shortcut": ""}},
        }
        await hass.async_block_till_done()

        with case(report, "media_inputs_select_native_exact_source_in_spoken_room"):
            text = "Przełącz wejście na HDMI2 w kuchni"
            shadow = await client.call(
                "polish_context_voice/process", text=text, dry_run=True,
                satellite_id=fixture["satellite"],
            )
            assert shadow["status"] == "dry_run" and shadow["targets"] == [bar.entity_id], shadow
            assert shadow["calls"][0]["data"] == {"source": "HDMI 2"}
            question = await voice(text)
            assert question["continue_conversation"] and not tv.changes and not bar.changes
            cid = question["conversation_id"]
            answer = await voice("Tak", conversation_id=cid)
            assert answer["response"]["response_type"] == "action_done", answer
            assert bar.changes == ["HDMI 2"] and not tv.changes
            again = await voice("Tak", conversation_id=cid)
            assert again["response"]["response_type"] != "action_done", again
            assert bar.changes == ["HDMI 2"]

        with case(report, "media_inputs_read_list_and_current_without_repeating_write"):
            result = await voice("Jakie wejścia ma telewizor?")
            assert result["response"]["speech"]["plain"]["speech"] == (
                "Dostępne wejścia to TV, HDMI-1."
            )
            result = await voice("Jakie wejście jest wybrane w kuchni?")
            assert result["response"]["speech"]["plain"]["speech"] == "Wybrane wejście to HDMI 2."
            result = await voice("Przełącz soundbar na HDMI 2 w kuchni")
            assert result["response"]["speech"]["plain"]["speech"] == (
                "To wejście jest już wybrane."
            )
            assert not tv.changes and bar.changes == ["HDMI 2"]

        with case(report, "media_inputs_revalidate_availability_after_question"):
            question = await voice("Przełącz telewizor na HDMI 1")
            assert question["continue_conversation"], question
            tv._attr_source_list = ["TV"]
            tv.async_write_ha_state()
            await hass.async_block_till_done()
            result = await voice("Tak", conversation_id=question["conversation_id"])
            assert result["response"]["response_type"] == "error", result
            assert not tv.changes and bar.changes == ["HDMI 2"]
    finally:
        runtime.music_settings = settings
        for player in (tv, bar):
            exposed_entities.async_expose_entity(hass, "conversation", player.entity_id, False)
            await player.async_remove()
            registry.async_remove(player.entity_id)
        await hass.async_block_till_done()

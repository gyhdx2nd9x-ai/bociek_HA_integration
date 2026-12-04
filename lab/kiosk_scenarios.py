"""Kiosk routing through actual HA device and entity registries."""

from homeassistant.components.homeassistant import exposed_entities
from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er


class LabKioskScreen(LightEntity):
    _attr_name = "Screen"
    _attr_unique_id = "lab_kiosk_screen_a"
    _attr_should_poll = False
    _attr_is_on = False
    _attr_brightness = 255
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        self._attr_brightness = kwargs.get("brightness", self._attr_brightness)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self.async_write_ha_state()


async def exercise_kiosks(hass, entry, fixture, client, agent, report, case):
    # Import the component only after HA has loaded the isolated copy.
    from custom_components.polish_context_voice.core.types import Call, Request
    from custom_components.polish_context_voice.ha.intents import HAExecutor

    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    device_ids = []
    entity_ids = []
    native_calls = []

    def device(key, area, manufacturer="kiosk_satellite"):
        entry_device = devices.async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={("esphome", f"lab-kiosk-{key}")},
            name=f"Lab panel {key}", manufacturer=manufacturer, model="bluetooth_proxy",
        )
        device_ids.append(entry_device.id)
        devices.async_update_device(entry_device.id, area_id=area)
        return entry_device.id

    def entity(device_id, key, domain, original_name, state, **attributes):
        control = registry.async_get_or_create(
            domain, "esphome", f"lab_kiosk_{key}", config_entry=entry, device_id=device_id,
            suggested_object_id=f"lab_kiosk_{key}", original_name=original_name,
        )
        entity_ids.append(control.entity_id)
        hass.states.async_set(control.entity_id, state, attributes)
        exposed_entities.async_expose_entity(hass, "conversation", control.entity_id, True)
        return control.entity_id

    async def preview(text, source):
        return await client.call(
            "polish_context_voice/process", text=text, dry_run=True, satellite_id=source,
        )

    async def voice(text):
        result = await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=source,
        )
        await hass.async_block_till_done()
        return result

    async def select_option(call):
        (entity_id,) = call.data["entity_id"]
        assert entity_id in {calendar, local_calendar, dashboard}, call.data
        native_calls.append((entity_id, call.data["option"]))
        current = hass.states.get(entity_id)
        hass.states.async_set(entity_id, call.data["option"], current.attributes)

    assert not hass.services.has_service("select", "select_option")
    light_component = hass.data["light"]
    platform = light_component._async_init_entity_platform("esphome-lab", "esphome", None)
    try:
        first = device("a", "living_room")
        second = device("b", "living_room")
        kitchen = device("c", "kitchen")
        other = device("d", "kitchen", manufacturer="another_vendor")
        source = entity(first, "assist_a", "assist_satellite", "Voice Assistant", "idle")
        screen_light = LabKioskScreen()
        await platform.async_add_entities([screen_light])
        screen = screen_light.entity_id
        assert registry.async_get(screen).original_name == "Screen"
        registry.async_update_entity(screen, name="Panel A", device_id=first)
        entity_ids.append(screen)
        exposed_entities.async_expose_entity(hass, "conversation", screen, True)
        entity(second, "screen_b", "light", "Screen", "off")
        playing = entity(kitchen, "playing_c", "switch", "Now Playing", "off")
        options = ["Closed", "Day", "Week", "Month", "Schedule"]
        local_calendar = entity(
            first, "calendar_a", "select", "Calendar view", "Closed", options=options,
        )
        calendar = entity(
            kitchen, "calendar_c", "select", "Calendar view", "Closed", options=options,
        )
        entity(other, "screen_d", "light", "Screen", "on")
        routes = ["dom/glowny", "dom/zuzycie-energii", "praca/zuzycie-energii", "local/private"]
        dashboard = entity(
            kitchen, "dashboard_c", "select", "Dashboard view", routes[0], options=routes,
        )
        default_dashboard = entity(
            kitchen, "default_dashboard_c", "select", "Default dashboard", routes[0],
            options=routes,
        )
        hass.services.async_register("select", "select_option", select_option)
        await hass.async_block_till_done()

        with case(report, "kiosk_source_owns_display_in_shared_area"):
            result = await preview("Włącz ekran", source)
            assert result["targets"] == [screen] and result["status"] == "dry_run", result
            assert result["calls"][0]["service"] == "turn_on", result
            ambiguous = await preview("Włącz ekran w salonie", source)
            assert ambiguous["reason"] == "ambiguous_target" and not ambiguous["calls"], ambiguous

        with case(report, "kiosk_explicit_room_and_provider_identity"):
            result = await preview("Pokaż co gra w kuchni", source)
            assert result["targets"] == [playing], result
            assert result["calls"][0]["service"] == "turn_on", result
            for text in ("Włącz ekran w kuchni", "Pokaż co gra"):
                missing = await preview(text, source)
                assert missing["reason"] == "kiosk_missing" and not missing["calls"], missing

        with case(report, "kiosk_calendar_runs_native_select_for_explicit_room"):
            for text, mode in (
                ("Pokaż kalendarz w kuchni", "Day"), ("Zamknij kalendarz w kuchni", "Closed"),
            ):
                result = await client.call(
                    "conversation/process", text=text, agent_id=agent, language="pl",
                    satellite_id=source,
                )
                assert result["response"]["response_type"] == "action_done", result
                assert native_calls[-1] == (calendar, mode) and hass.states.is_state(calendar, mode)
            assert len(native_calls) == 2

        with case(report, "kiosk_calendar_views_preserve_source_and_explicit_room"):
            for text, expected, mode in (
                ("Pokaż kalendarz tygodniowy", local_calendar, "Week"),
                ("Pokaż kalendarz miesięczny w kuchni", calendar, "Month"),
                ("Pokaż listę wydarzeń na ekranie w kuchni", calendar, "Schedule"),
            ):
                result = await voice(text)
                assert result["response"]["response_type"] == "action_done", result
                assert native_calls[-1] == (expected, mode)
            assert hass.states.is_state(local_calendar, "Week")
            assert hass.states.is_state(calendar, "Schedule")
            for text in ("Pokaż kalendarz na jutro", "Pokaż kalendarz w tym tygodniu"):
                dated = await preview(text, source)
                assert dated["route"] == "ha_calendar" and not dated["calls"], dated

        with case(report, "kiosk_screen_native_brightness_uses_the_issuing_device"):
            command = "Ustaw jasność ekranu na 35 procent"
            result = await preview(command, source)
            assert result["targets"] == [screen] and result["status"] == "dry_run", result
            assert result["calls"][0]["data"] == {"brightness_pct": 35}, result
            assert hass.states.is_state(screen, "off")
            result = await voice(command)
            assert result["response"]["response_type"] == "action_done", result
            assert hass.states.get(screen).attributes["brightness"] == 89
            assert hass.states.is_state("light.lab_kiosk_screen_b", "off")
            result = await voice("Ustaw ekran na 0 procent")
            assert result["response"]["response_type"] == "action_done", result
            assert hass.states.is_state(screen, "off")

        with case(report, "kiosk_calendar_ignores_unexposed_controls_and_checks_live_options"):
            before = len(native_calls)
            hass.states.async_set(calendar, "Closed", {"options": ["Closed", "Week"]})
            await hass.async_block_till_done()
            missing = await preview("Pokaż kalendarz miesięczny w kuchni", source)
            assert not missing["calls"], missing
            exposed_entities.async_expose_entity(hass, "conversation", playing, False)
            await hass.async_block_till_done()
            hidden = await preview("Pokaż co gra w kuchni", source)
            assert not hidden["calls"], hidden
            assert len(native_calls) == before

        with case(report, "kiosk_dashboard_native_select_only_changes_the_current_view"):
            command = "Pokaż pulpit dom zużycie energii w kuchni"
            result = await preview(command, source)
            assert result["targets"] == [dashboard] and result["status"] == "dry_run", result
            assert result["calls"][0]["data"] == {"option": routes[1]}, result
            before = len(native_calls)
            result = await client.call(
                "conversation/process", text=command, agent_id=agent, language="pl",
                satellite_id=source,
            )
            assert result["response"]["response_type"] == "action_done", result
            assert native_calls[before:] == [(dashboard, routes[1])]
            assert hass.states.is_state(default_dashboard, routes[0])

        with case(report, "kiosk_dashboard_native_refuses_ambiguous_unlisted_and_stale_routes"):
            before = len(native_calls)
            for command, reason in (
                ("Pokaż pulpit zużycie energii w kuchni", "dashboard_ambiguous"),
                ("Pokaż pulpit private w kuchni", "dashboard_missing"),
            ):
                result = await preview(command, source)
                assert result["reason"] == reason and not result["calls"], result
            hass.states.async_set(dashboard, routes[0], {"options": [routes[0]]})
            await hass.async_block_till_done()
            call = Call("select", "select_option", (dashboard,), {"option": routes[1]})
            try:
                await HAExecutor(hass).execute(call, Request("Test nieaktualnego planu"))
            except HomeAssistantError as err:
                assert str(err) == "Select option unavailable", err
            else:
                raise AssertionError("The Home Assistant executor accepted a stale option")
            assert len(native_calls) == before

        with case(report, "kiosk_light_is_not_in_whole_room_lighting"):
            result = await preview("Zgaś wszystkie światła", fixture["satellite"])
            assert result["targets"] and screen not in result["targets"], result
            assert all("lab_kiosk" not in target for target in result["targets"]), result
    finally:
        await light_component._async_destroy_platform("esphome-lab")
        hass.services.async_remove("select", "select_option")
        for entity_id in reversed(entity_ids):
            exposed_entities.async_expose_entity(hass, "conversation", entity_id, False)
            hass.states.async_remove(entity_id)
            registry.async_remove(entity_id)
        for device_id in reversed(device_ids):
            devices.async_remove_device(device_id)
        await hass.async_block_till_done()

"""Check the vacuum route using native HA registries and a virtual segment service."""

import voluptuous as vol
from homeassistant.components.homeassistant import exposed_entities
from homeassistant.components.vacuum import (
    Segment,
    StateVacuumEntity,
    VacuumActivity,
    VacuumEntityFeature,
)
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component


async def exercise_vacuum(hass, client, agent, user, report, case, satellite_id):
    registry = er.async_get(hass)
    robot = registry.async_get_or_create("vacuum", "dreame_vacuum", "lab_vacuum")
    entity_id = robot.entity_id
    domain, service = "dreame_vacuum", "vacuum_clean_segment"
    calls = []

    @callback
    def clean(call):
        calls.append((call.context.user_id, dict(call.data)))

    hass.services.async_register(
        domain, service, clean,
        schema=vol.Schema({vol.Required("entity_id"): [str], vol.Required("segments"): [int]}),
    )
    hass.states.async_set(
        entity_id,
        "docked",
        {
            "selected_map": "Testowa mapa",
            "rooms": {"Testowa mapa": [{"id": 7, "name": "Gabinet"}]},
            "cleangenius": "Routine cleaning",
            "cleangenius_mode": "Vacuum and mop",
        },
    )
    exposed_entities.async_expose_entity(hass, "conversation", entity_id, True)
    await hass.async_block_till_done()
    try:
        with case(report, "vacuum_native_preview_is_read_only_and_scoped_to_one_segment"):
            result = await client.call(
                "call_service",
                domain="polish_context_voice",
                service="preview",
                service_data={"text": "odkurz gabinet"},
                return_response=True,
            )
            plan = result["response"]
            assert plan["status"] == "dry_run", plan
            assert plan["targets"] == [entity_id], plan
            assert plan["calls"][0]["data"] == {"segments": [7]}, plan
            assert not calls

        with case(report, "vacuum_native_conversation_returns_success_after_one_virtual_call"):
            result = await client.call(
                "conversation/process", text="odkurz gabinet", agent_id=agent, language="pl"
            )
            assert result["response"]["response_type"] == "action_done", result
            assert calls == [(user.id, {"entity_id": [entity_id], "segments": [7]})], calls

        with case(report, "vacuum_native_unmapped_room_does_not_expand_to_full_clean"):
            result = await client.call(
                "polish_context_voice/process", text="odkurz szklarnię", dry_run=False
            )
            assert result["reason"] == "vacuum_room_not_mapped", result
            assert not result["calls"] and len(calls) == 1

        with case(report, "vacuum_native_replaces_an_older_device_confirmation"):
            switch_id = "switch.lab_test_switch"
            assert hass.states.get(switch_id).state == "off"
            options = {"agent_id": agent, "language": "pl", "satellite_id": satellite_id}
            prompt = await client.call(
                "conversation/process", text="włącz gniazdo testowe", **options
            )
            assert prompt["continue_conversation"], prompt
            options["conversation_id"] = prompt["conversation_id"]

            result = await client.call("conversation/process", text="odkurz gabinet", **options)
            assert result["response"]["response_type"] == "action_done", result
            assert calls == [(user.id, {"entity_id": [entity_id], "segments": [7]})] * 2, calls

            reply = await client.call("conversation/process", text="tak", **options)
            assert reply["response"]["response_type"] == "error", reply
            assert not reply["continue_conversation"]
            assert hass.states.get(switch_id).state == "off"
        with case(report, "vacuum_native_unavailable_or_failed_device_uses_short_reply"):
            options = {"agent_id": agent, "language": "pl", "text": "odkurz gabinet"}
            before = hass.states.get(entity_id)
            hass.services.async_remove(domain, service)
            result = await client.call("conversation/process", **options)
            assert result["response"]["speech"]["plain"]["speech"] == "Nie mogę ci z tym pomóc."
            hass.states.async_set(entity_id, "unavailable", dict(before.attributes))
            await hass.async_block_till_done()
            result = await client.call("conversation/process", **options)
            assert result["response"]["speech"]["plain"]["speech"] == "Nie mogę ci z tym pomóc."
            assert len(calls) == 2
    finally:
        exposed_entities.async_expose_entity(hass, "conversation", entity_id, False)
        hass.services.async_remove(domain, service)
        hass.states.async_remove(entity_id)
        registry.async_remove(entity_id)
        await hass.async_block_till_done()


LAB_VACUUM_FEATURES = (
    VacuumEntityFeature.START | VacuumEntityFeature.PAUSE
    | VacuumEntityFeature.STOP | VacuumEntityFeature.RETURN_HOME
)


class LabVacuum(StateVacuumEntity):
    _attr_should_poll = False
    _attr_activity = VacuumActivity.CLEANING
    _attr_supported_features = LAB_VACUUM_FEATURES

    def __init__(self, name):
        self._attr_name = name
        self._attr_unique_id = f"lab_native_vacuum_{name}"
        self.calls = []

    def activity_changed(self, activity):
        self._attr_activity = activity
        self.async_write_ha_state()

    async def async_start(self):
        self.calls.append("start")
        self.activity_changed(VacuumActivity.CLEANING)

    async def async_pause(self):
        self.calls.append("pause")
        self.activity_changed(VacuumActivity.PAUSED)

    async def async_stop(self, **kwargs):
        self.calls.append("stop")
        self.activity_changed(VacuumActivity.IDLE)

    async def async_return_to_base(self, **kwargs):
        self.calls.append("return_to_base")
        self.activity_changed(VacuumActivity.RETURNING)


async def exercise_native_vacuum_controls(hass, client, agent, report, case, satellite_id):
    assert await async_setup_component(hass, "vacuum", {})
    salon = LabVacuum("Mova testowa")
    kitchen = LabVacuum("Roborock testowy")
    await hass.data["vacuum"].async_add_entities([salon, kitchen])
    registry = er.async_get(hass)

    async def voice(text, **kwargs):
        answer = await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=satellite_id, **kwargs,
        )
        await hass.async_block_till_done()
        return answer

    def speech(result):
        return result["response"]["speech"]["plain"]["speech"]

    try:
        for robot, area in ((salon, "living_room"), (kitchen, "kitchen")):
            registry.async_update_entity(robot.entity_id, area_id=area, aliases={"Robot"})
            exposed_entities.async_expose_entity(hass, "conversation", robot.entity_id, True)
        await hass.async_block_till_done()

        with case(report, "vacuum_native_controls_use_state_and_local_or_spoken_room"):
            result = await client.call(
                "polish_context_voice/process", text="Wstrzymaj sprzątanie w kuchni", dry_run=True,
                satellite_id=satellite_id,
            )
            assert result["targets"] == [kitchen.entity_id], result
            assert result["calls"][0]["service"] == "pause", result
            assert not salon.calls and not kitchen.calls
            assert speech(await voice("Czy odkurzacz pracuje w kuchni?")) == "Odkurzacz sprząta."
            answer = await voice("Wstrzymaj sprzątanie w kuchni")
            assert answer["response"]["response_type"] == "action_done", answer
            assert speech(await voice("Co robi odkurzacz w kuchni?")) == (
                "Sprzątanie jest wstrzymane."
            )
            await voice("Wstrzymaj sprzątanie")
            assert salon.calls == kitchen.calls == ["pause"]

        with case(report, "vacuum_native_resume_is_bounded_by_the_live_paused_state"):
            prompt = await voice("Wznów sprzątanie w kuchni")
            assert prompt["continue_conversation"] and kitchen.calls == ["pause"], prompt
            answer = await voice("Tak", conversation_id=prompt["conversation_id"])
            assert answer["response"]["response_type"] == "action_done", answer
            assert kitchen.calls == ["pause", "start"]
            await voice("Tak", conversation_id=prompt["conversation_id"])
            assert kitchen.calls == ["pause", "start"]
            prompt = await voice("Wznów sprzątanie")
            assert prompt["continue_conversation"], prompt
            salon.activity_changed(VacuumActivity.DOCKED)
            await hass.async_block_till_done()
            answer = await voice("Tak", conversation_id=prompt["conversation_id"])
            assert speech(answer) == "Nie ma wstrzymanego sprzątania.", answer
            assert salon.calls == ["pause"]

        with case(report, "vacuum_native_stop_and_return_to_base_use_exact_named_robot"):
            answer = await voice("Zatrzymaj odkurzacz Roborock testowy")
            assert answer["response"]["response_type"] == "action_done", answer
            answer = await voice("Odeślij odkurzacz do bazy w kuchni")
            assert answer["response"]["response_type"] == "action_done", answer
            assert kitchen.calls == ["pause", "start", "stop", "return_to_base"]
            assert salon.calls == ["pause"]
            assert speech(await voice("Co robi odkurzacz Robot w kuchni?")) == (
                "Odkurzacz wraca do bazy."
            )
            assert speech(await voice("Co robi odkurzacz Robot?")) == "Odkurzacz jest w bazie."
            answer = await voice("Odeślij odkurzacz do bazy")
            assert speech(answer) == "Odkurzacz jest w bazie.", answer
            assert salon.calls == ["pause"]
    finally:
        await salon.async_remove(force_remove=True)
        await kitchen.async_remove(force_remove=True)
        await hass.async_block_till_done()


class LabMappedVacuum(LabVacuum):
    _attr_activity = VacuumActivity.DOCKED
    _attr_supported_features = LAB_VACUUM_FEATURES | VacuumEntityFeature.CLEAN_AREA
    segments = [Segment("a", "Kuchnia"), Segment("b", "Salon")]

    async def async_get_segments(self):
        return self.segments

    async def async_clean_segments(self, segment_ids, **kwargs):
        self.calls.append(("clean_area", tuple(segment_ids)))
        self.activity_changed(VacuumActivity.CLEANING)


async def exercise_vacuum_cleaning(hass, client, agent, report, case, satellite_id):
    registry = er.async_get(hass)
    robot = LabMappedVacuum("Robot z mapą HA")
    await hass.data["vacuum"].async_add_entities([robot])
    robot_id = robot.entity_id
    dreame_id = None

    def mapping(areas):
        registry.async_update_entity_options(
            robot_id, "vacuum", {
                "area_mapping": areas,
                "last_seen_segments": [{"id": s.id, "name": s.name} for s in robot.segments],
            },
        )

    async def voice(text, **kwargs):
        response = await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=satellite_id, **kwargs,
        )
        await hass.async_block_till_done()
        return response

    async def preview(text):
        return await client.call(
            "polish_context_voice/process", text=text, dry_run=True, satellite_id=satellite_id,
        )

    try:
        registry.async_update_entity(robot_id, area_id="office")
        exposed_entities.async_expose_entity(hass, "conversation", robot_id, True)
        mapping({"kitchen": ["a"], "living_room": ["b"]})
        await hass.async_block_till_done()

        with case(report, "vacuum_native_clean_area_uses_ha_mapping_not_the_dock_room"):
            result = await preview("Odkurz aneks")
            assert not robot.calls
            assert result["status"] == "dry_run" and result["targets"] == [robot_id], result
            assert result["area_ids"] == ["kitchen"], result
            assert result["calls"][0]["data"] == {"cleaning_area_id": ["kitchen"]}, result
            answer = await voice("Odkurz kuchnię")
            assert answer["response"]["response_type"] == "action_done", answer
            assert robot.calls == [("clean_area", ("a",))]
            await voice("Odkurz salon")
            assert robot.calls == [("clean_area", ("a",))]  # An existing run stays active.

        with case(report, "vacuum_native_unmapped_room_never_starts_the_whole_program"):
            robot.activity_changed(VacuumActivity.DOCKED)
            await hass.async_block_till_done()
            result = await preview("Posprzątaj w biurze")
            assert result["reason"] == "vacuum_room_not_mapped" and not result["calls"], result
            result = await preview("Odkurz nieznane pomieszczenie")
            assert result["reason"] == "unknown_location" and not result["calls"], result
            floor = await preview("Posprzątaj na parterze")
            assert not floor["calls"], floor
            result = await preview("Posprzątaj")
            assert result["targets"] == [robot_id] and result["calls"][0]["service"] == "start"
            answer = await voice("Posprzątaj")
            assert answer["response"]["response_type"] == "action_done", answer
            assert robot.calls == [("clean_area", ("a",)), "start"]

        with case(report, "vacuum_native_remap_invalidates_a_waiting_confirmation"):
            robot.activity_changed(VacuumActivity.DOCKED)
            labels = lr.async_get(hass)
            label = labels.async_get_label_by_name("voice_confirm")
            if label is None:
                label = labels.async_create("voice_confirm")
            registry.async_update_entity(robot_id, labels={label.label_id})
            await hass.async_block_till_done()
            question = await voice("Odkurz kuchnię")
            assert question["continue_conversation"], question
            mapping({"kitchen": ["b"], "living_room": ["a"]})
            await hass.async_block_till_done()
            answer = await voice("Tak", conversation_id=question["conversation_id"])
            assert answer["response"]["response_type"] == "error", answer
            assert robot.calls == [("clean_area", ("a",)), "start"]
            registry.async_update_entity(robot_id, labels=set())
            await hass.async_block_till_done()

        with case(report, "vacuum_matching_dreame_program_keeps_genius_mode_in_mixed_installation"):
            dreame_id = registry.async_get_or_create(
                "vacuum", "dreame_vacuum", "lab_mixed_dreame",
            ).entity_id
            attrs = {
                "selected_map": "Mapa", "rooms": {"Mapa": [{"id": 7, "name": "Kuchnia"}]},
                "cleangenius": "Routine cleaning", "cleangenius_mode": "Vacuum and mop",
            }
            hass.states.async_set(dreame_id, "docked", attrs)
            exposed_entities.async_expose_entity(hass, "conversation", dreame_id, True)
            await hass.async_block_till_done()
            result = await preview("Odkurz kuchnię")
            assert result["targets"] == [dreame_id], result
            assert result["calls"][0]["data"] == {"segments": [7]}, result
            hass.states.async_set(dreame_id, "docked", attrs | {"cleangenius_mode": "Sweeping"})
            await hass.async_block_till_done()
            denied = await preview("Odkurz kuchnię")
            assert denied["reason"] == "vacuum_genius_mode_not_ready", denied
            assert not denied["calls"]
            result = await preview("Odkurz salon")
            assert result["targets"] == [robot_id] and result["area_ids"] == ["living_room"], result
    finally:
        if dreame_id:
            exposed_entities.async_expose_entity(hass, "conversation", dreame_id, False)
            hass.states.async_remove(dreame_id)
            registry.async_remove(dreame_id)
        await robot.async_remove(force_remove=True)
        await hass.async_block_till_done()

"""Native Conversation dispatch for approved HA scenes, buttons and automations."""

from homeassistant.components.automation.config import async_validate_config
from homeassistant.components.automation.util import async_process_single_config
from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.components.homeassistant import exposed_entities
from homeassistant.components.scene.entity import Scene
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component

GATE = "sensor.lab_routine_gate"
AUTOMATION = "automation.lab_voice_automation"


class LabButton(ButtonEntity):
    _attr_should_poll = False

    def __init__(self, name, device_class=None):
        self._attr_name = name
        self._attr_unique_id = name
        self._attr_device_class = device_class
        self.presses = 0

    async def async_press(self):
        self.presses += 1


class LabScene(Scene):
    _attr_name = "Lab voice scene"
    _attr_unique_id = "lab_voice_scene"

    def __init__(self):
        self.activations = 0

    async def async_activate(self, **kwargs):
        self.activations += 1


async def exercise_routines(hass, fixture, client, agent, report, case):
    registry = er.async_get(hass)
    label = lr.async_get(hass).async_get_label_by_name("voice_routine")
    assert label is not None
    assert await async_setup_component(hass, "button", {})
    assert await async_setup_component(hass, "input_button", {
        "input_button": {"lab_bell_helper": {"name": "Lab bell helper"}},
    })
    assert await async_setup_component(hass, "scene", {})
    button = LabButton("Lab bell button")
    restart = LabButton("Lab restart button", ButtonDeviceClass.RESTART)
    scene = LabScene()
    await hass.data["button"].async_add_entities([button, restart])
    await hass.data["scene"].async_add_entities([scene])
    hass.states.async_set(GATE, "closed")
    automation_config = await async_validate_config(
        hass, {
            "automation": [{
                "id": "lab_voice_automation",
                "alias": "Lab voice automation",
                "triggers": [{"trigger": "event", "event_type": "pcv_lab_unrelated"}],
                "conditions": [{"condition": "state", "entity_id": GATE, "state": "open"}],
                "actions": [{"event": "pcv_lab_voice_automation"}],
            }],
        },
    )
    await async_process_single_config(
        hass, automation_config, hass.data["automation"], "lab_voice_automation",
    )
    automation_events = []
    unsubscribe = hass.bus.async_listen(
        "pcv_lab_voice_automation", lambda event: automation_events.append(event),
    )

    async def voice(text, **kwargs):
        result = await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=fixture["satellite"], **kwargs,
        )
        await hass.async_block_till_done()
        return result

    async def confirm(text):
        prompt = await voice(text)
        assert prompt["continue_conversation"], prompt
        return await voice("Tak", conversation_id=prompt["conversation_id"])

    def speech(response):
        return response["response"]["speech"]["plain"]["speech"]

    helper = "input_button.lab_bell_helper"
    ids = [button.entity_id, restart.entity_id, scene.entity_id, AUTOMATION, helper]
    try:
        for entity_id, alias, area in (
            (button.entity_id, "dzwonek", "living_room"),
            (restart.entity_id, "restart", "living_room"),
            (scene.entity_id, "kino", "living_room"),
            (AUTOMATION, "wieczór", None),
            (helper, "dzwonek", "kitchen"),
        ):
            registry.async_update_entity(
                entity_id, aliases={alias}, area_id=area, labels={label.label_id},
            )
            exposed_entities.async_expose_entity(hass, "conversation", entity_id, True)
        await hass.async_block_till_done()

        with case(report, "routine_native_first_activation_of_fresh_scene_and_buttons"):
            assert hass.states.is_state(scene.entity_id, "unknown")
            assert hass.states.is_state(button.entity_id, "unknown")
            result = await confirm("Włącz scenę kino")
            assert result["response"]["response_type"] == "action_done", result
            assert scene.activations == 1
            result = await confirm("Naciśnij przycisk dzwonek w kuchni")
            assert result["response"]["response_type"] == "action_done", result
            assert not hass.states.is_state(helper, "unknown")
            assert button.presses == 0
            result = await confirm("Wciśnij przycisk dzwonek")
            assert result["response"]["response_type"] == "action_done", result
            assert button.presses == 1

        with case(report, "routine_native_button_blocks_admin_actions_and_revoked_labels"):
            refused = await voice("Naciśnij przycisk restart")
            assert refused["response"]["response_type"] == "error", refused
            assert restart.presses == 0
            question = await voice("Naciśnij przycisk dzwonek")
            assert question["continue_conversation"], question
            registry.async_update_entity(button.entity_id, labels=set())
            await hass.async_block_till_done()
            reply = await voice("Tak", conversation_id=question["conversation_id"])
            assert reply["response"]["response_type"] == "error", reply
            assert button.presses == 1

        with case(report, "routine_native_automation_obeys_conditions_and_reports_actual_start"):
            response = await confirm("Uruchom automatyzację wieczór")
            assert speech(response) == "Automatyzacja się nie uruchomiła.", response
            assert not automation_events
            hass.states.async_set(GATE, "open")
            await hass.async_block_till_done()
            response = await confirm("Uruchom automatyzację wieczór")
            assert speech(response) == "Automatyzacja ruszyła.", response
            assert len(automation_events) == 1
            await hass.services.async_call(
                "automation", "turn_off", {"entity_id": AUTOMATION}, blocking=True,
            )
            await hass.async_block_till_done()
            disabled = await voice("Uruchom automatyzację wieczór")
            assert speech(disabled) == "Automatyzacja jest wyłączona.", disabled
            assert len(automation_events) == 1
    finally:
        unsubscribe()
        for entity_id in ids:
            exposed_entities.async_expose_entity(hass, "conversation", entity_id, False)
        await hass.data["automation"].get_entity(AUTOMATION).async_remove(force_remove=True)
        await hass.data["input_button"].yaml_collection.async_load([])
        for entity in (scene, restart, button):
            await entity.async_remove(force_remove=True)
        hass.states.async_remove(GATE)
        await hass.async_block_till_done()

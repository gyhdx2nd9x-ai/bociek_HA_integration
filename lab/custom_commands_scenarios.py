"""Exercise actual HA storage, permissions, preview and conversation."""

from homeassistant.auth.const import GROUP_ID_READ_ONLY
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er

TYPE = "polish_context_voice/custom_commands"
ENTITY = "light.lab_table_light"


async def exercise_custom_commands(hass, entry, fixture, client, agent, report, case):
    from custom_components.polish_context_voice.core.types import Request
    from custom_components.polish_context_voice.ha.custom_commands import KEY, CustomCommands

    runtime = hass.data["polish_context_voice"][entry.entry_id]
    store = runtime.custom_commands
    registry = er.async_get(hass)
    target = registry.async_get(ENTITY).id
    payload = {
        "phrases": ["Zaczynamy kolację", "Czas na kolację"], "target": target,
        "action": "turn_on", "area": None, "value": None, "confirm": True, "enabled": True,
    }

    async def voice(text, **kwargs):
        answer = await client.call(
            "conversation/process", text=text, agent_id=agent, language="pl",
            satellite_id=fixture["satellite"], **kwargs,
        )
        await hass.async_block_till_done()
        return answer

    async def ws(**kwargs):
        return await client.call(TYPE, **kwargs)

    try:
        with case(report, "custom_command_saved_locally_and_preview_does_not_execute"):
            before = hass.states.get(ENTITY).state
            data = await ws()
            assert any(row["id"] == target for row in data["targets"]), data["targets"]
            preview = await ws(operation="preview", rule=payload)
            assert preview["actions"] == ["light.turn_on"] and preview["confirmation"], preview
            revision = data["revision"]
            data = await ws(operation="save", rule=payload, revision=revision)
            rule_id = data["rules"][0]["id"]
            assert hass.states.is_state(ENTITY, before)
            assert data["rules"][0]["phrases"] == payload["phrases"]
            result = await client.call(
                "polish_context_voice/trial", text="Czas na kolację", area="living_room",
            )
            assert result["status"] == "dry_run" and result["actions"] == ["light.turn_on"]
            assert hass.states.is_state(ENTITY, before)
            await ws(operation="save", rule=payload, revision=revision,
                     expected_error="invalid_custom_command")
            await ws(operation="save", rule=payload, revision=data["revision"],
                     expected_error="invalid_custom_command")
            await ws(operation="save", rule=payload | {"phrases": ["Tak"]},
                     revision=data["revision"], expected_error="invalid_custom_command")

        with case(report, "custom_commands_survive_storage_reload_and_entity_rename"):
            hass.data.pop(KEY)
            assert await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
            runtime = hass.data["polish_context_voice"][entry.entry_id]
            reopened = runtime.custom_commands
            assert isinstance(reopened, CustomCommands) and reopened is not store
            assert reopened.rules == store.rules and reopened.revision == store.revision
            moved = ENTITY + "_renamed"
            registry.async_update_entity(ENTITY, new_entity_id=moved)
            await hass.async_block_till_done()
            try:
                result = await client.call(
                    "polish_context_voice/process", text="Czas na kolacje!",
                    dry_run=True, satellite_id=fixture["satellite"],
                )
                assert result["targets"] == [moved], result
            finally:
                registry.async_update_entity(moved, new_entity_id=ENTITY)
                await hass.async_block_till_done()

        with case(report, "custom_command_exact_phrase_and_revision_bound_confirmation"):
            unmatched = await voice("Czas na kolację albo obiad")
            assert unmatched["response"]["response_type"] == "error", unmatched
            question = await voice("Czas na kolację")
            assert question["continue_conversation"], question
            before = hass.states.get(ENTITY).state
            await ws(operation="save", rule=payload | {"action": "turn_off"},
                     rule_id=rule_id, revision=reopened.revision)
            refused = await voice("Tak", conversation_id=question["conversation_id"])
            assert refused["response"]["response_type"] == "error", refused
            assert hass.states.is_state(ENTITY, before)
            question = await voice("Zaczynamy kolację")
            result = await voice("Tak", conversation_id=question["conversation_id"])
            assert result["response"]["response_type"] == "action_done", result
            assert hass.states.is_state(ENTITY, "off")
            await ws(operation="save", rule=payload | {"enabled": False},
                     rule_id=rule_id, revision=reopened.revision)
            result = await voice("Czas na kolację")
            assert result["response"]["response_type"] == "error", result

        with case(report, "custom_command_uses_the_satellite_room"):
            state = hass.states.get(ENTITY)
            hass.states.async_set(
                ENTITY, state.state,
                dict(state.attributes) | {"supported_color_modes": ["brightness"]},
            )
            await hass.async_block_till_done()
            try:
                scoped = payload | {"area": "living_room", "action": "brightness",
                                    "value": 35, "confirm": False}
                await ws(operation="save", rule=scoped, rule_id=rule_id, revision=reopened.revision)
                for room, expected in (("living_room", ["light.turn_on"]), ("kitchen", [])):
                    result = await client.call(
                        "polish_context_voice/trial", text="Czas na kolację", area=room,
                    )
                    assert result["actions"] == expected, result
                result = await client.call(
                    "polish_context_voice/process", text="Czas na kolację",
                    dry_run=True, satellite_id=fixture["satellite"],
                )
                assert result["calls"][0]["data"] == {"brightness_pct": 35}, result
            finally:
                hass.states.async_set(ENTITY, state.state, state.attributes)
                await hass.async_block_till_done()

        with case(report, "custom_command_respects_ha_read_only_permissions"):
            reader = await hass.auth.async_create_user("Custom command reader",
                                                       group_ids=[GROUP_ID_READ_ONLY])
            # Runtime checks normal HA authorization after the same confirmation path.
            await ws(operation="save", rule=payload, rule_id=rule_id, revision=reopened.revision)
            request = Request("Czas na kolację", user_id=reader.id, conversation_id="reader")
            context = Context(user_id=reader.id)
            question = await runtime.process(request, context)
            assert question.status == "confirm", question
            refused = await runtime.process(
                Request("Tak", user_id=reader.id, conversation_id="reader"), context,
            )
            assert refused.status == "error" and hass.states.is_state(ENTITY, "off"), refused
    finally:
        live = runtime.custom_commands
        for identifier in tuple(live.rules):
            await ws(operation="delete", rule_id=identifier, revision=live.revision)
        await hass.async_block_till_done()

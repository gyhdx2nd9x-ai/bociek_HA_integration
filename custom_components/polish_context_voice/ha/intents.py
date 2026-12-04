"""Execution boundary: exact service targets with HA user permissions and Context."""

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.homeassistant import exposed_entities
from homeassistant.exceptions import HomeAssistantError

from ..core.climate_presets import preset_options
from ..core.diagnostics import measure_service_call, measure_stage
from ..core.light_color import color_error
from ..core.media_inputs import source_options
from ..core.routines import state_available
from ..core.vacuum import vacuum_supports
from ..core.water_heater import supports_target_temperature, target_in_range


class HAExecutor:
    def __init__(self, hass, context=None):
        self.hass = hass
        self.context = context  # One executor per request, never shared between conversations.

    async def preflight(self, calls, request):
        with measure_stage("ha_preflight"):
            await self._preflight(calls, request)

    async def _preflight(self, calls, request):
        user = None
        if request.user_id:
            user = await self.hass.auth.async_get_user(request.user_id)
            if user is None or not user.is_active:
                raise HomeAssistantError("User unavailable")
        for call in calls:
            if not self.hass.services.has_service(call.domain, call.service):
                raise HomeAssistantError("Service unavailable")
            for entity_id in dict.fromkeys((*call.entity_ids, *call.guard_entity_ids)):
                state = self.hass.states.get(entity_id)
                domain = entity_id.partition(".")[0]
                if state is None or not state_available(domain, state.state):
                    raise HomeAssistantError("Entity unavailable")
                if (
                    call.required_state is not None and entity_id in call.entity_ids
                    and state.state != call.required_state
                ):
                    raise HomeAssistantError("Entity state changed")
                if (
                    call.domain == "select" and call.service == "select_option"
                    and entity_id in call.entity_ids
                ):
                    options = state.attributes.get("options")
                    if (
                        not isinstance(options, (list, tuple))
                        or call.data.get("option") not in options
                    ):
                        raise HomeAssistantError("Select option unavailable")
                if (
                    call.domain == "light" and call.service == "turn_on"
                    and entity_id in call.entity_ids
                    and ("color_name" in call.data or "color_temp_kelvin" in call.data)
                    and color_error(state.attributes, call.data)
                ):
                    raise HomeAssistantError("Light color capability changed")
                if (
                    call.domain == "media_player" and call.service == "select_source"
                    and entity_id in call.entity_ids
                    and (
                        call.data.get("source") not in source_options(state.attributes)
                        or len(state.attributes.get("group_members") or ()) > 1
                    )
                ):
                    raise HomeAssistantError("Media input unavailable")
                if (
                    call.domain == "climate" and call.service == "set_preset_mode"
                    and entity_id in call.entity_ids
                    and call.data.get("preset_mode") not in preset_options(state.attributes)
                ):
                    raise HomeAssistantError("Climate preset unavailable")
                if (
                    call.domain == "water_heater" and call.service == "set_temperature"
                    and entity_id in call.entity_ids
                    and (
                        state.attributes.get("temperature_unit")
                        != self.hass.config.units.temperature_unit
                        or not supports_target_temperature(state.attributes)
                        or not target_in_range(state.attributes, call.data.get("temperature"))
                    )
                ):
                    raise HomeAssistantError("Water heater temperature capability changed")
                if (
                    call.domain == "vacuum" and call.required_state is not None
                    and entity_id in call.entity_ids
                    and not vacuum_supports(state.attributes, call.service)
                ):
                    raise HomeAssistantError("Vacuum capability changed")
                if not exposed_entities.async_should_expose(self.hass, "conversation", entity_id):
                    raise HomeAssistantError("Entity no longer exposed")
                if user and not user.permissions.check_entity(entity_id, POLICY_CONTROL):
                    raise HomeAssistantError("Control not permitted")

    async def execute(self, call, request, *, revalidate=None):
        await self.preflight((call,), request)
        if revalidate is not None:
            revalidate()
        with measure_service_call():
            await self.hass.services.async_call(
                call.domain,
                call.service,
                {**call.data, "entity_id": list(call.entity_ids)},
                blocking=True,
                context=self.context,
            )

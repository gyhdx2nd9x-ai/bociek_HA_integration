"""Versioned, instance-local commands with exact phrases and stable entity targets."""

from asyncio import Lock
from dataclasses import asdict, dataclass
from uuid import uuid4

from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from ..core.capability_catalog import definition_for, prepare_entity
from ..core.communication import ACTION_FAILED_SPEECH
from ..core.context import resolve_scope
from ..core.context.dialogue import classify_reply, reply_words
from ..core.policy import evaluate
from ..core.resolver import Resolution
from ..core.routines import BUTTON_BLOCKED_CLASSES, BUTTON_DOMAINS, ROUTINE_SERVICES
from ..core.types import Action, Call, Proposal, Result, Risk

KEY = "polish_context_voice.commands"
MAX_RULES = 200
ACTIONS = {
    "turn_on": ("Włącz", {"light", "switch", "fan", "humidifier", "media_player"}),
    "turn_off": ("Wyłącz", {"light", "switch", "fan", "humidifier", "media_player"}),
    "brightness": ("Ustaw jasność", {"light"}),
    "open_cover": ("Otwórz", {"cover"}),
    "close_cover": ("Zamknij", {"cover"}),
    "run": ("Uruchom", {"script", "scene", "automation"}),
    "press": ("Naciśnij", BUTTON_DOMAINS),
}


class CommandError(ValueError):
    """A user-facing command configuration error."""


@dataclass(frozen=True)
class Rule:
    id: str
    phrases: tuple[str, ...]
    target: str
    action: str
    area: str | None
    value: int | None
    confirm: bool
    enabled: bool

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or set(data) != set(cls.__dataclass_fields__):
            raise CommandError("Nieprawidłowe dane komendy.")
        rule = cls(**{**data, "phrases": tuple(data["phrases"])}) if isinstance(
            data["phrases"], (list, tuple)
        ) else None
        if (
            rule is None or not all(isinstance(key, str) and 0 < len(key) <= 128
                                     for key in (rule.id, rule.target, rule.action))
            or rule.action not in ACTIONS
            or rule.area is not None and (
                not isinstance(rule.area, str) or not 0 < len(rule.area) <= 128
            )
            or type(rule.enabled) is not bool or type(rule.confirm) is not bool
            or not 1 <= len(rule.phrases) <= 12
        ):
            raise CommandError("Sprawdź komendę, akcję oraz urządzenie.")
        if rule.action == "brightness":
            if type(rule.value) is not int or not 0 <= rule.value <= 100:
                raise CommandError("Podaj jasność od 0 do 100 procent.")
        elif rule.value is not None:
            raise CommandError("Ta akcja nie przyjmuje wartości.")
        for phrase in rule.phrases:
            if (
                not isinstance(phrase, str) or not 1 <= len(phrase) <= 120
                or not any(char.isalnum() for char in phrase)
                or any(ord(char) < 32 for char in phrase)
                or classify_reply(phrase) is not None
            ):
                raise CommandError("Dodaj pełną frazę. Odpowiedzi typu „tak” są zarezerwowane.")
        return rule


class CustomCommands:
    def __init__(self, hass):
        self.hass = hass
        self.store = Store(hass, 1, KEY, private=True, atomic_writes=True)
        self.lock = Lock()
        self.revision = 0
        self.rules = {}
        self.by_phrase = {}
        self.loaded = False
        self.read_only = False

    async def load(self):
        async with self.lock:
            if self.loaded:
                return
            try:
                data = await self.store.async_load()
                if data is not None:
                    rules = [Rule.parse(row) for row in data["rules"]]
                    if len({rule.id for rule in rules}) != len(rules):
                        raise CommandError("Powielony identyfikator.")
                    index = self.build_index(rules)
                    self.revision = data["revision"]
                    if type(self.revision) is not int or self.revision < 0:
                        raise CommandError("Nieprawidłowa wersja danych.")
                    self.rules = {rule.id: rule for rule in rules}
                    self.install_index(index)
            except (ValueError, KeyError, TypeError, OSError, HomeAssistantError):
                self.read_only = True
            self.loaded = True

    @staticmethod
    def build_index(rules):
        if len(rules) > MAX_RULES:
            raise CommandError(f"Możesz dodać do {MAX_RULES} komend.")
        index = {}
        for rule in rules:
            for phrase in rule.phrases:
                key = reply_words(phrase), rule.area
                if key in index:
                    raise CommandError("Ta fraza jest już przypisana w tym zakresie.")
                index[key] = rule
        return index

    def find(self, request, model_provider):
        if not self.by_phrase or len(request.text) > 160:
            return None
        key = reply_words(request.text)
        if not key:
            return None
        # Resolve room context only when an exact phrase is configured.
        candidates = self.by_phrase.get(key)
        if not candidates:
            return None
        scope = resolve_scope(Proposal(Action.ON, "custom"), request, model_provider())
        if scope.error:
            return None
        local = candidates.get(scope.areas[0]) if scope.areas else None
        rule = local if local and local.enabled else candidates.get(None)
        return rule if rule and rule.enabled else None

    def target(self, rule, model):
        entry = er.async_get(self.hass).async_get(rule.target)
        return model.entities.get(entry.entity_id) if entry else None

    def list(self, model):
        targets = []
        brightness = definition_for(Action.BRIGHTNESS)
        brightness_probe = Proposal(Action.BRIGHTNESS, "named", value=50)
        for entity in model.entities.values():
            if not eligible(entity):
                continue
            actions = [name for name, (_, domains) in ACTIONS.items() if entity.domain in domains]
            if (
                "brightness" in actions
                and prepare_entity(brightness, brightness_probe, entity).operation is None
            ):
                actions.remove("brightness")
            if not actions:
                continue
            entry = er.async_get(self.hass).async_get(entity.id)
            if entry:
                targets.append({
                    "id": entry.id, "name": entity.name, "entity_id": entity.id,
                    "area": entity.area_id, "actions": actions,
                })
        return {
            "revision": self.revision, "read_only": self.read_only,
            "rules": [asdict(rule) for rule in self.rules.values()],
            "targets": sorted(targets, key=lambda item: item["name"].casefold()),
            "areas": [{"id": area.id, "name": area.name} for area in model.areas.values()],
            "actions": {name: label for name, (label, _) in ACTIONS.items()},
        }

    async def save(self, operation, revision, raw, identifier, model):
        async with self.lock:
            if self.read_only:
                raise CommandError("Komendy są dostępne tylko do odczytu.")
            if self.hass.state is CoreState.stopping:
                raise CommandError("Home Assistant jest w trakcie zamykania.")
            if type(revision) is not int or revision != self.revision:
                raise CommandError("Lista komend się zmieniła. Odśwież ją przed zapisem.")
            updated = self.rules.copy()
            if identifier and identifier not in updated:
                raise CommandError("Tej komendy już nie ma.")
            if operation == "delete":
                if not identifier:
                    raise CommandError("Wybierz komendę do usunięcia.")
                del updated[identifier]
            else:
                rule = Rule.parse({**raw, "id": identifier or uuid4().hex})
                if rule.enabled or not identifier:
                    result = self.plan_rule(rule, model)
                    if not result.calls:
                        raise CommandError(result.speech)
                updated[rule.id] = rule
            index = self.build_index(updated.values())
            new_data = {
                "revision": revision + 1,
                "rules": [{**asdict(rule), "phrases": list(rule.phrases)}
                          for rule in updated.values()],
            }
            await self.store.async_save(new_data)
            # Store logs write failures; acknowledge only after reading the saved data.
            if await self.store.async_load() != new_data:
                raise CommandError("Nie udało się zapisać komend w konfiguracji HA.")
            self.revision = revision + 1
            self.rules = updated
            self.install_index(index)

    def install_index(self, index):
        by_phrase = {}
        for (phrase, area), rule in index.items():
            by_phrase.setdefault(phrase, {})[area] = rule
        self.by_phrase = by_phrase

    def plan(self, identifier, request, model):
        rule = self.rules.get(identifier)
        if not rule or not rule.enabled:
            return Result("clarify", "Komenda się zmieniła.", reason="plan_changed"), rule
        scope = resolve_scope(Proposal(Action.ON, "custom"), request, model)
        if scope.error or (rule.area and rule.area not in scope.areas):
            return Result("clarify", "Komenda jest przypisana do innego pokoju."), rule
        return self.plan_rule(rule, model), rule

    def plan_rule(self, rule, model):
        entity = self.target(rule, model)
        if rule.area and rule.area not in model.areas:
            return Result("blocked", "Tego pokoju już nie ma w Home Assistant.")
        if not entity or not eligible(entity) or not entity.available:
            return Result("blocked", ACTION_FAILED_SPEECH, reason="no_targets")
        label, domains = ACTIONS[rule.action]
        if entity.domain not in domains:
            return Result("blocked", "Ta encja nie obsługuje wybranej akcji.")
        area = (entity.area_id,) if entity.area_id else ()
        if rule.action in {"run", "press"}:
            data, state = {}, None
            if entity.domain == "automation":
                if entity.state != "on":
                    return Result("blocked", "Automatyzacja jest wyłączona.")
                data, state = {"skip_condition": False}, "on"
            call = Call(entity.domain, ROUTINE_SERVICES[entity.domain], (entity.id,), data,
                        required_state=state)
            verb = "Nacisnąć" if rule.action == "press" else "Uruchomić"
            return Result(
                "confirm", f"{verb} „{entity.name}”?",
                targets=(entity.id,), calls=(call,), area_ids=area, risk=Risk.MEDIUM,
                reason="confirmation_required", confidence=1, confidence_class="high",
            )
        result = evaluate(Proposal(Action(rule.action), "named", value=rule.value),
                          Resolution((entity,), area))
        if rule.confirm and result.status == "ready":
            result.status = "confirm"
            verbs = {"turn_on": "Włączyć", "turn_off": "Wyłączyć", "brightness": "Ustawić jasność"}
            result.speech = f"{verbs.get(rule.action, label)} „{entity.name}”?"
            result.reason = "confirmation_required"
        return result


def eligible(entity):
    return (
        entity.exposed and not entity.labels & {"voice_block", "voice_high_risk"}
        and entity.device_class not in BUTTON_BLOCKED_CLASSES | {"garage", "gate", "door", "lock"}
        and (entity.domain == "scene" or not entity.members)
        and not entity.attributes.get("group_members")
    )

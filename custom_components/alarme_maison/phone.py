"""Appel des téléphones par l'intégration Appel Maison, si elle est installée."""

from __future__ import annotations

from collections.abc import Callable
import copy
from datetime import datetime
import importlib
import logging
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later

from .const import (
    CALL_BACKUP,
    CALL_BACKUP_CAMERA,
    CALL_CAMERA,
    CALL_DURESS,
    CALL_ID,
    CALL_PAUSE,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)
APPEL = "appel_maison"
RED = "#ff8a80"
BACKUPS = (CALL_BACKUP, CALL_BACKUP_CAMERA)
EVENT_ANSWERED = f"{APPEL}_call_answered"
EVENT_DECLINED = f"{APPEL}_call_declined"
EVENT_MISSED = f"{APPEL}_call_missed"


def _text(ident: str, size: str, color: str = "#ffffff", **content: str) -> dict:
    return {
        "id": ident,
        "columns": [
            {
                "type": "text",
                "id": f"{ident}_t",
                "size": size,
                "color": color,
                "weight": 700 if size != "m" else 500,
                "align": "center",
                **content,
            }
        ],
    }


def _row(ident: str, element: dict[str, Any]) -> dict[str, Any]:
    return {"id": ident, "columns": [{"id": f"{ident}_e", **element}]}


def _screen(name: str, **zones: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "main": name,
        "pages": [{"id": name, "portrait": {"background": None, "zones": zones}}],
    }


def _template(ident: str, template: str) -> dict[str, str]:
    return {"id": ident, "kind": "template", "template": template}


WHEN = "{{ now().strftime('%d.%m à %H:%M:%S') }}"


def _alarm(ident: str, name: str, entity_id: str, camera: bool) -> dict[str, Any]:
    """Appel d'alarme, avec ou sans image ; modifiable dans le panneau Appel Maison."""

    def top(prefix: str) -> list[dict[str, Any]]:
        return [
            _text(f"{prefix}_titre", "l", RED, text="ALARME"),
            _text(f"{prefix}_capteur", "xl", source="capteur"),
            _text(f"{prefix}_detail", "m", source="detail"),
        ]

    # La caméra vient de « overrides » à chaque appel.
    stream = {"type": "stream", "muted": True, "fit": "contain"}
    state = {"type": "entity", "entity_id": entity_id, "show_icon": True}
    return {
        "id": ident,
        "name": name,
        "priority": "critical",
        "targets": {"all": True},
        "ring": {"timeout": 60, "cooldown": 0},
        "data_sources": [
            _template("capteur", "{{ capteur | default('Appel de test', true) }}"),
            _template(
                "detail",
                "{{ (mode_nom | default('', true) ~ ' · ').removeprefix(' · ') }}"
                + WHEN,
            ),
            _template(
                "annonce", "Alarme. {{ capteur | default('Appel de test', true) }}."
            ),
        ],
        "screens": {
            "ringing": _screen(
                "sonne",
                top=top("sonne"),
                middle=[_row("sonne_image", stream)] if camera else [],
            ),
            "active": _screen(
                "decroche",
                top=top("decroche"),
                middle=[
                    _row("etat", stream if camera else state),
                    _row("voix", {"type": "tts", "source": "annonce"}),
                ],
                bottom=[
                    _row(
                        "boutons",
                        {
                            "type": "button",
                            "action_id": "desarmer",
                            "icon": "mdi:shield-off",
                            "color": "#2e7d32",
                        },
                    )
                ],
            ),
        },
        "actions": [
            {
                "id": "desarmer",
                "kind": "perform",
                "label": "Désarmer",
                "perform": {
                    "perform_action": "alarm_control_panel.alarm_disarm",
                    "target": {"entity_id": entity_id},
                },
                "requires_code": True,
                "close_call_after": True,
            }
        ],
    }


def _duress() -> dict[str, Any]:
    """Appel des personnes de secours quand un code sous contrainte est tapé."""

    def top(prefix: str) -> list[dict[str, Any]]:
        return [
            _text(f"{prefix}_titre", "l", RED, text="CODE SOUS CONTRAINTE"),
            _text(f"{prefix}_qui", "xl", source="qui"),
            _text(f"{prefix}_detail", "m", source="detail"),
            _text(
                f"{prefix}_quoi",
                "m",
                text="Préviens la police. N'appelle pas la personne : "
                "son téléphone pourrait la mettre en danger.",
            ),
        ]

    return {
        "id": CALL_DURESS,
        "name": "Alarme Maison · contrainte",
        "priority": "critical",
        "targets": {"all": False},
        "ring": {"timeout": 60, "cooldown": 0},
        "data_sources": [
            _template("qui", "{{ utilisateur | default('Appel de test', true) }}"),
            _template("detail", WHEN),
        ],
        "screens": {
            "ringing": _screen("sonne", top=top("sonne")),
            "active": _screen(
                "decroche",
                top=top("decroche"),
                bottom=[
                    _row(
                        "boutons",
                        {
                            "type": "button",
                            "action_id": "police",
                            "icon": "mdi:phone",
                            "color": "#c62828",
                        },
                    )
                ],
            ),
        },
        "actions": [
            {
                "id": "police",
                "kind": "tel",
                "label": "Police (117)",
                "target": "117",
            }
        ],
    }


class _Chain:
    """Suite d'appels, jusqu'à ce que quelqu'un décroche."""

    def __init__(self, caller: PhoneCaller) -> None:
        self.caller = caller
        self.queue: list[str] = []
        self.current: str | None = None
        self.data: dict[str, Any] = {}
        self._cancel_timer: Callable[[], None] | None = None

    async def async_start(self, queue: list[str], data: dict[str, Any]) -> None:
        self.stop()
        self.queue, self.data = list(queue), data
        await self._next()

    def stop(self) -> None:
        self.queue, self.current = [], None
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    async def _next(self, _now: datetime | None = None) -> None:
        self._cancel_timer = None
        if not self.queue:
            self.current = None
            return
        self.current = call_id = self.queue.pop(0)
        started = await self.caller.async_ring(call_id, self.data)
        if not started and self.current == call_id:
            # Appel désactivé dans le panneau, ou trop rapproché : au suivant.
            self._later()

    def _later(self) -> None:
        self.current = None
        if self.queue:
            self._cancel_timer = async_call_later(
                self.caller.hass, CALL_PAUSE, self._next
            )

    @callback
    def handle(self, event_type: str, call_id: str) -> None:
        """Suite donnée à un appel : manqué, refusé ou décroché."""
        if call_id != self.current:
            return
        if event_type == EVENT_ANSWERED:
            self.stop()
            return
        if event_type == EVENT_DECLINED:
            # Refusé partout : inutile d'insister, on passe aux secours.
            self.queue = [c for c in self.queue if c in BACKUPS and call_id not in BACKUPS]
        self._later()


class PhoneCaller:
    """Lance et arrête les appels ; ne fait rien sans Appel Maison."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        *,
        attempts: int,
        backup: list[str],
        duress: list[str],
        cameras: bool,
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.attempts = attempts
        self.backup = backup
        self.duress = duress
        self.cameras = cameras
        self._alarm = _Chain(self)
        self._duress = _Chain(self)
        self._unsubs: list[Callable[[], None]] = []

    async def async_start(self) -> None:
        """Prépare les appels et suit leurs réponses."""
        for event_type in (EVENT_ANSWERED, EVENT_DECLINED, EVENT_MISSED):
            self._unsubs.append(self.hass.bus.async_listen(event_type, self._event))
        await self.async_prepare()

    @callback
    def async_stop(self) -> None:
        """Arrête les rappels."""
        self._alarm.stop()
        self._duress.stop()
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def _event(self, event: Event) -> None:
        for chain in (self._alarm, self._duress):
            chain.handle(event.event_type, event.data.get("definition_id"))

    def _runtime(self) -> Any | None:
        entries = self.hass.config_entries.async_loaded_entries(APPEL)
        return entries[0].runtime_data if entries else None

    async def async_prepare(self) -> bool:
        """Crée les appels qui manquent et tient à jour leurs destinataires."""
        if (runtime := self._runtime()) is None:
            return False
        try:
            store = runtime.store
            entity_id = er.async_get(self.hass).async_get_entity_id(
                "alarm_control_panel", DOMAIN, self.entry_id
            )
            validation = importlib.import_module(
                f"custom_components.{APPEL}.validation"
            )

            async def ensure(new: dict[str, Any], **forced: Any) -> dict[str, Any]:
                """Crée l'appel, ou ne corrige que les champs imposés."""
                old = store.definitions.get(new["id"])
                wanted = await validation.async_validate_definition(
                    self.hass, {**(old or new), **copy.deepcopy(forced)}
                )
                if wanted != old:
                    store.async_set_definition(wanted)
                return wanted

            main = await ensure(_alarm(CALL_ID, "Alarme Maison", entity_id, False))
            if self.cameras:
                # Mêmes destinataires et même sonnerie que l'appel principal.
                await ensure(
                    _alarm(CALL_CAMERA, "Alarme Maison · caméra", entity_id, True),
                    targets=main["targets"],
                    ring=main["ring"],
                    priority=main["priority"],
                )
            if self.backup:
                targets = {"all": False, "user_ids": self.backup}
                name = "Alarme Maison · secours"
                await ensure(
                    _alarm(CALL_BACKUP, name, entity_id, False), targets=targets
                )
                if self.cameras:
                    await ensure(
                        _alarm(CALL_BACKUP_CAMERA, f"{name} caméra", entity_id, True),
                        targets=targets,
                    )
            if self.duress:
                await ensure(
                    _duress(), targets={"all": False, "user_ids": self.duress}
                )
        except Exception:
            _LOGGER.exception("Impossible de préparer les appels dans Appel Maison")
            return CALL_ID in runtime.store.definitions
        return True

    async def async_alarm(self, variables: dict[str, Any], camera: str | None) -> None:
        """Fait sonner les téléphones, puis les secours si personne ne décroche."""
        await self.async_cancel()
        if not await self.async_prepare():
            return
        queue = [CALL_CAMERA if camera else CALL_ID] * self.attempts
        if self.backup:
            queue += [CALL_BACKUP_CAMERA if camera else CALL_BACKUP] * self.attempts
        data: dict[str, Any] = {"variables": variables}
        if camera:
            data["overrides"] = {"camera_entity": camera}
        await self._alarm.async_start(queue, data)

    async def async_duress(self, variables: dict[str, Any]) -> None:
        """Prévient discrètement les personnes de secours."""
        if not self.duress:
            _LOGGER.warning(
                "Code sous contrainte : aucune personne de secours à appeler"
            )
            return
        if await self.async_prepare():
            await self._duress.async_start(
                [CALL_DURESS] * self.attempts, {"variables": variables}
            )

    async def async_cancel(self) -> None:
        """Arrête la sonnerie et les rappels de l'alarme."""
        self._alarm.stop()
        if self._runtime() is not None:
            for call_id in (CALL_ID, CALL_CAMERA, *BACKUPS):
                await self._service("cancel_call", {"call_id": call_id})

    async def async_ring(self, call_id: str, data: dict[str, Any]) -> bool:
        """Lance un appel ; vrai s'il sonne."""
        if (runtime := self._runtime()) is None:
            return False
        if not await self._service("trigger_call", {"call_id": call_id, **data}):
            return False
        return any(
            call.definition_id == call_id and call.is_active
            for call in runtime.calls.calls.values()
        )

    async def _service(self, name: str, data: dict[str, Any]) -> bool:
        try:
            await self.hass.services.async_call(APPEL, name, data, blocking=True)
        except Exception:
            _LOGGER.exception("Appel Maison : échec de %s", name)
            return False
        return True

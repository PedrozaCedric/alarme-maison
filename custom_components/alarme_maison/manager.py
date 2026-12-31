"""Logique de l'alarme : états, temporisations, capteurs, codes et actions."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
)
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .codes import verify_code
from .const import (
    BUS_EVENT,
    CONF_ACTIONS,
    CONF_ALWAYS,
    CONF_CAN_ARM,
    CONF_CAN_DISARM,
    CONF_CODE_TO_ARM,
    CONF_DELAYED,
    CONF_ENTRY_DELAY,
    CONF_EVENTS,
    CONF_EXIT_DELAY,
    CONF_HASH,
    CONF_IGNORE_OPEN,
    CONF_IMMEDIATE,
    CONF_MODE,
    CONF_MODES,
    CONF_PERSONAL,
    CONF_PHONE,
    CONF_SALT,
    CONF_TRIGGER_TIME,
    CONF_USER,
    DOMAIN,
    EV_ARMED,
    EV_ARMING,
    EV_DISARMED,
    EV_ENDED,
    EV_PENDING,
    EV_REFUSED,
    EV_TRIGGERED,
    EV_WRONG_CODE,
    HISTORY_SIZE,
    LOCK_SECONDS,
    MAX_FAILURES,
    MODES,
    MOTION_CLASSES,
    NO_USER,
    SUB_ACTION,
    SUB_CODE,
    SUB_MODE,
)
from .phone import PhoneCaller

_LOGGER = logging.getLogger(__name__)

DISARMED = "disarmed"
ARMING = "arming"
ARMED = "armed"
PENDING = "pending"
TRIGGERED = "triggered"


def _store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.state")


async def async_remove_store(hass: HomeAssistant) -> None:
    """Supprime l'état enregistré."""
    await _store(hass).async_remove()


def _error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


@dataclass(slots=True)
class Mode:
    """Un mode d'armement."""

    key: str
    name: str
    immediate: list[str]
    delayed: list[str]
    exit_delay: int
    entry_delay: int
    ignore_open: bool

    @property
    def sensors(self) -> list[str]:
        return [*self.immediate, *self.delayed]


@dataclass(slots=True)
class CodeEntry:
    """Un code et son propriétaire."""

    name: str
    user_id: str | None
    salt: str
    digest: str
    can_arm: bool
    can_disarm: bool


@dataclass(slots=True)
class ActionEntry:
    """Une séquence d'actions liée à des événements."""

    events: set[str]
    modes: set[str]
    script: Script


@dataclass(slots=True)
class State:
    """État courant, enregistré à chaque changement."""

    phase: str = DISARMED
    mode: str | None = None
    since: str | None = None
    deadline: str | None = None
    force: bool = False
    changed_by: str | None = None
    triggered_by: list[str] = field(default_factory=list)
    refused_by: list[str] = field(default_factory=list)
    bypassed: list[str] = field(default_factory=list)


class AlarmManager:
    """Cœur de l'alarme."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        options = entry.options
        self.always: list[str] = list(options.get(CONF_ALWAYS, []))
        self.trigger_time = int(options.get(CONF_TRIGGER_TIME, 180))
        self.code_to_arm = bool(options.get(CONF_CODE_TO_ARM, True))
        self.personal = bool(options.get(CONF_PERSONAL, True))
        self.modes: dict[str, Mode] = {}
        self.codes: list[CodeEntry] = []
        self.actions: list[ActionEntry] = []
        self.state = State()
        # Dernières alarmes, la plus récente en premier.
        self.history: list[dict[str, Any]] = []
        self.phone = (
            PhoneCaller(hass, entry.entry_id) if options.get(CONF_PHONE, True) else None
        )

        self._store = _store(hass)
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []
        self._cancel_timer: Callable[[], None] | None = None
        self._auth_lock = asyncio.Lock()
        self._failures: dict[str | None, int] = {}
        self._locked_until: dict[str | None, datetime] = {}

    # ------------------------------------------------------------------ cycle de vie

    async def async_load(self) -> None:
        """Lit la configuration et l'état enregistré."""
        for sub in self.entry.subentries.values():
            data = sub.data
            if sub.subentry_type == SUB_MODE:
                key = data[CONF_MODE]
                self.modes[key] = Mode(
                    key=key,
                    name=sub.title,
                    immediate=list(data.get(CONF_IMMEDIATE, [])),
                    delayed=list(data.get(CONF_DELAYED, [])),
                    exit_delay=int(data.get(CONF_EXIT_DELAY, 0)),
                    entry_delay=int(data.get(CONF_ENTRY_DELAY, 0)),
                    ignore_open=bool(data.get(CONF_IGNORE_OPEN, False)),
                )
            elif sub.subentry_type == SUB_CODE:
                user_id = data.get(CONF_USER)
                self.codes.append(
                    CodeEntry(
                        name=sub.title,
                        user_id=None if user_id == NO_USER else user_id,
                        salt=data[CONF_SALT],
                        digest=data[CONF_HASH],
                        can_arm=data.get(CONF_CAN_ARM, True),
                        can_disarm=data.get(CONF_CAN_DISARM, True),
                    )
                )
            elif sub.subentry_type == SUB_ACTION:
                try:
                    sequence = await async_validate_actions_config(
                        self.hass, cv.SCRIPT_SCHEMA(data.get(CONF_ACTIONS, []))
                    )
                except Exception as err:  # noqa: BLE001 - une action cassée ne doit pas bloquer l'alarme
                    _LOGGER.error("Action « %s » ignorée : %s", sub.title, err)
                    continue
                self.actions.append(
                    ActionEntry(
                        events=set(data[CONF_EVENTS]),
                        modes=set(data.get(CONF_MODES, [])),
                        script=Script(
                            self.hass,
                            sequence,
                            sub.title,
                            DOMAIN,
                            script_mode="restart",
                            logger=_LOGGER,
                        ),
                    )
                )
        self.modes = {key: self.modes[key] for key in MODES if key in self.modes}

        if stored := await self._store.async_load():
            known = State.__dataclass_fields__
            self.state = State(**{k: v for k, v in stored.items() if k in known})
            self.history = stored.get("history", [])
        if self.state.mode is not None and self.state.mode not in self.modes:
            _LOGGER.warning(
                "Le mode %s n'existe plus : l'alarme est désarmée", self.state.mode
            )
            self.state = State()
            self._save()

    @callback
    def async_start(self) -> None:
        """Surveille les capteurs dès que Home Assistant a fini de démarrer."""
        self._unsubs.append(async_at_started(self.hass, self._async_started))

    async def _async_started(self, _hass: HomeAssistant) -> None:
        sensors = set(self.always)
        for mode in self.modes.values():
            sensors.update(mode.sensors)
        if sensors:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, sensors, self._sensor_changed
                )
            )
        if self.state.deadline:
            # Un délai échu pendant l'arrêt est traité tout de suite.
            self._schedule(dt_util.parse_datetime(self.state.deadline))
        for entity_id in sorted(sensors):
            if self._is_open(entity_id):
                self._evaluate(entity_id)
        self._notify()
        if self.phone:
            await self.phone.async_prepare()

    async def async_stop(self) -> None:
        """Libère tout ; l'état reste enregistré."""
        self._stop_timer()
        while self._unsubs:
            self._unsubs.pop()()
        for action in self.actions:
            await action.script.async_stop()
            # Absent des versions plus anciennes de Home Assistant.
            if unload := getattr(action.script, "async_unload", None):
                await unload()

    # ------------------------------------------------------------------ lecture

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Prévient l'entité à chaque changement."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @property
    def mode(self) -> Mode | None:
        return self.modes.get(self.state.mode) if self.state.mode else None

    @property
    def ha_state(self) -> str:
        """État au format alarm_control_panel."""
        if self.state.phase == ARMED and self.state.mode:
            return self.state.mode
        return self.state.phase

    def _is_open(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == STATE_ON

    def _is_motion(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return (
            state is not None
            and state.attributes.get("device_class") in MOTION_CLASSES
        )

    def open_sensors(self, mode: Mode) -> list[str]:
        """Ouvertures du mode qui ne sont pas refermées (mouvements exclus)."""
        return [
            e for e in mode.sensors if self._is_open(e) and not self._is_motion(e)
        ]

    def unavailable_sensors(self, mode: Mode) -> list[str]:
        """Capteurs du mode qui ne répondent pas."""
        result = []
        for entity_id in mode.sensors:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                result.append(entity_id)
        return result

    def names(self, entity_ids: Iterable[str]) -> str:
        """Noms lisibles, séparés par des virgules."""
        return ", ".join(
            state.name if (state := self.hass.states.get(e)) else e for e in entity_ids
        )

    # ------------------------------------------------------------------ commandes

    async def async_arm(
        self, key: str, code: str | None, context: Context | None, force: bool = False
    ) -> None:
        """Arme un mode, après vérification du code."""
        if (mode := self.modes.get(key)) is None:
            raise _error("unknown_mode")
        self._check_can_arm()
        # Déjà armée : changer de mode revient à désarmer, donc même exigence.
        author = await self._authorize(
            code, context, disarm=self.state.phase != DISARMED
        )
        # L'état a pu changer pendant la vérification du code.
        self._check_can_arm()

        if not (force or mode.ignore_open):
            opened = self.open_sensors(mode)
            if mode.exit_delay:
                # On peut encore sortir par une porte temporisée.
                opened = [e for e in opened if e in mode.immediate]
            if opened:
                self._refuse(mode, opened, author)
                raise _error("sensors_open", sensors=self.names(opened))

        self.state = State(
            phase=ARMING,
            mode=key,
            force=force,
            changed_by=author,
            bypassed=[e for e in self.always if self._is_open(e)],
        )
        if mode.exit_delay:
            self._enter(ARMING, mode.exit_delay)
            self._fire([EV_ARMING])
        else:
            self._finish_arming()

    def _check_can_arm(self) -> None:
        if self.state.phase in (PENDING, TRIGGERED):
            raise _error("disarm_first")

    async def async_disarm(self, code: str | None, context: Context | None) -> None:
        """Désarme, après vérification du code."""
        author = await self._authorize(code, context, disarm=True)
        if self.state.phase == DISARMED:
            return
        previous = self.state
        if previous.phase == TRIGGERED:
            self._close_history(author or "")
        self.state = State(
            changed_by=author,
            # Un capteur permanent encore actif ne relance pas l'alarme tout de suite.
            bypassed=[e for e in self.always if self._is_open(e)],
        )
        self._enter(DISARMED)
        events = [EV_DISARMED]
        if previous.phase == TRIGGERED:
            events.insert(0, EV_ENDED)
        self._fire(events, mode=previous.mode, sensors=previous.triggered_by)

    @callback
    def async_trigger(self) -> None:
        """Déclenchement manuel (bouton panique)."""
        if self.state.phase != TRIGGERED:
            self._trigger([])

    # ------------------------------------------------------------------ codes

    async def _authorize(
        self, code: str | None, context: Context | None, *, disarm: bool
    ) -> str | None:
        """Vérifie le code et retourne le nom de son propriétaire."""
        user_id = context.user_id if context else None
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        session = user.name if user else None
        if not self.codes or (not disarm and not self.code_to_arm and not code):
            return session
        if not code:
            raise _error("code_required")

        # Une vérification à la fois : le compteur d'essais ne peut pas être contourné.
        async with self._auth_lock:
            now = dt_util.utcnow()
            if (until := self._locked_until.get(user_id)) and until > now:
                raise _error(
                    "locked", seconds=str(int((until - now).total_seconds()) + 1)
                )
            candidates = await self._candidates(user_id)
            match = await self.hass.async_add_executor_job(
                _find_code, code, candidates
            )
            if match is None:
                failures = self._failures.get(user_id, 0) + 1
                if failures >= MAX_FAILURES:
                    self._locked_until[user_id] = now + timedelta(seconds=LOCK_SECONDS)
                    failures = 0
                self._failures[user_id] = failures
                _LOGGER.warning("Code faux (session : %s)", session or "aucune")
                self._fire([EV_WRONG_CODE], user=session)
                raise _error("wrong_code")
            self._failures.pop(user_id, None)
        if not (match.can_disarm if disarm else match.can_arm):
            raise _error("not_allowed", name=match.name)
        return match.name

    async def _candidates(self, user_id: str | None) -> list[CodeEntry]:
        """Codes acceptés pour cette session.

        Un compte qui possède un code n'accepte que le sien ; un compte sans code
        (tablette murale) ou une automatisation accepte tous les codes.
        """
        if self.personal and user_id:
            own = [c for c in self.codes if c.user_id == user_id]
            if own:
                return own
        valid = []
        for item in self.codes:
            if item.user_id:
                owner = await self.hass.auth.async_get_user(item.user_id)
                if owner is None or not owner.is_active:
                    continue
            valid.append(item)
        return valid

    # ------------------------------------------------------------------ capteurs

    @callback
    def _sensor_changed(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        old, new = event.data["old_state"], event.data["new_state"]
        if new is not None and new.state == STATE_OFF:
            if entity_id in self.state.bypassed:
                self.state.bypassed.remove(entity_id)
                self._save()
        elif (
            new is not None
            and new.state == STATE_ON
            and (old is None or old.state != STATE_ON)
        ):
            self._evaluate(entity_id)
        self._notify()

    @callback
    def _evaluate(self, entity_id: str) -> None:
        """Décide quoi faire d'un capteur qui vient de s'activer."""
        state, mode = self.state, self.mode
        if entity_id in state.bypassed:
            return
        always = entity_id in self.always
        if state.phase == TRIGGERED:
            if entity_id not in state.triggered_by and (
                always or (mode and entity_id in mode.sensors)
            ):
                state.triggered_by.append(entity_id)
                if self.history:
                    self.history[0]["sensors"].append(self.names([entity_id]))
                self._save()
            return
        if always:
            self._trigger([entity_id])
        elif mode is None or state.phase == ARMING:
            return
        elif entity_id in mode.immediate:
            self._trigger([entity_id])
        elif entity_id in mode.delayed and state.phase == ARMED:
            if not mode.entry_delay:
                self._trigger([entity_id])
                return
            state.triggered_by = [entity_id]
            self._enter(PENDING, mode.entry_delay)
            self._fire([EV_PENDING])

    # ------------------------------------------------------------------ transitions

    @callback
    def _trigger(self, sensors: list[str]) -> None:
        if self.state.phase == PENDING:
            sensors = list(dict.fromkeys([*self.state.triggered_by, *sensors]))
        self.state.triggered_by = sensors
        self.history.insert(
            0,
            {
                "start": dt_util.utcnow().isoformat(),
                "sensors": [self.names([e]) for e in sensors],
                "mode": self.mode.name if self.mode else None,
                "end": None,
                "by": None,
            },
        )
        del self.history[HISTORY_SIZE:]
        self._enter(TRIGGERED, self.trigger_time)
        self._fire([EV_TRIGGERED])

    @callback
    def _close_history(self, author: str | None) -> None:
        """Note la fin de l'alarme en cours (author None : durée écoulée)."""
        if self.history:
            self.history[0]["end"] = dt_util.utcnow().isoformat()
            self.history[0]["by"] = author

    @callback
    def _refuse(self, mode: Mode, opened: list[str], author: str | None) -> None:
        self.state.refused_by = opened
        self._save()
        self._notify()
        self._fire([EV_REFUSED], mode=mode.key, sensors=opened, user=author)

    @callback
    def _finish_arming(self) -> None:
        mode = self.mode
        assert mode is not None
        opened = self.open_sensors(mode)
        if opened and not (self.state.force or mode.ignore_open):
            author = self.state.changed_by
            self.state = State(changed_by=author, bypassed=self.state.bypassed)
            self._enter(DISARMED)
            self._refuse(mode, opened, author)
            return
        self._bypass_open()
        self._enter(ARMED)
        self._fire([EV_ARMED])

    @callback
    def _bypass_open(self) -> None:
        """Ignore ce qui est encore actif, jusqu'au retour au repos."""
        watched = [*self.always, *(self.mode.sensors if self.mode else [])]
        self.state.bypassed = list(
            dict.fromkeys(
                [*self.state.bypassed, *(e for e in watched if self._is_open(e))]
            )
        )

    @callback
    def _timer_done(self, _now: datetime) -> None:
        self._cancel_timer = None
        phase = self.state.phase
        if phase == ARMING:
            self._finish_arming()
        elif phase == PENDING:
            self._trigger([])
        elif phase == TRIGGERED:
            sensors = self.state.triggered_by
            self._close_history(None)
            self._bypass_open()
            self.state.triggered_by = []
            self._enter(ARMED if self.state.mode else DISARMED)
            self._fire([EV_ENDED], sensors=sensors)

    @callback
    def _enter(self, phase: str, seconds: int = 0) -> None:
        """Change d'état et programme la fin éventuelle."""
        now = dt_util.utcnow()
        self.state.phase = phase
        self.state.since = now.isoformat()
        self.state.deadline = None
        self._stop_timer()
        if seconds:
            deadline = now + timedelta(seconds=seconds)
            self.state.deadline = deadline.isoformat()
            self._schedule(deadline)
        self._save()
        self._notify()

    @callback
    def _schedule(self, deadline: datetime | None) -> None:
        self._stop_timer()
        if deadline:
            self._cancel_timer = async_track_point_in_utc_time(
                self.hass, self._timer_done, deadline
            )

    @callback
    def _stop_timer(self) -> None:
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    @callback
    def _save(self) -> None:
        data = {
            name: (list(value) if isinstance(value, list) else value)
            for name in State.__dataclass_fields__
            for value in (getattr(self.state, name),)
        }
        data["history"] = copy.deepcopy(self.history)
        self.hass.async_create_task(self._store.async_save(data), f"{DOMAIN} save")

    # ------------------------------------------------------------------ actions

    @callback
    def _fire(
        self,
        events: list[str],
        *,
        mode: str | None = None,
        sensors: list[str] | None = None,
        user: str | None = None,
    ) -> None:
        """Publie l'événement et lance les actions concernées (une fois chacune)."""
        key = mode or self.state.mode
        sensors = self.state.triggered_by if sensors is None else sensors
        base = {
            "mode": key,
            "mode_nom": self.modes[key].name if key in self.modes else "",
            "capteurs": list(sensors),
            "capteur": self.names(sensors),
            "utilisateur": user or self.state.changed_by or "",
        }
        for event in events:
            self.hass.bus.async_fire(BUS_EVENT, {"evenement": event, **base})

        if self.phone and EV_TRIGGERED in events:
            call = {**base, "capteur": base["capteur"] or "Déclenchée à la main"}
            self.hass.async_create_task(self.phone.async_call(call), f"{DOMAIN} call")
        elif self.phone and EV_DISARMED in events:
            self.hass.async_create_task(self.phone.async_cancel(), f"{DOMAIN} call")

        # Fin d'alerte : une sirène en boucle ne doit pas continuer.
        stop = EV_DISARMED in events or EV_ENDED in events
        for action in self.actions:
            hits = [e for e in events if e in action.events]
            if hits and action.modes and key not in action.modes:
                hits = []
            if hits or stop:
                variables = {"evenement": hits[-1], **base} if hits else None
                self.hass.async_create_task(
                    self._run(action.script, variables), f"{DOMAIN} action"
                )

    async def _run(self, script: Script, variables: dict[str, Any] | None) -> None:
        if variables is None:
            await script.async_stop()
            return
        await script.async_run(variables, Context())


def _find_code(code: str, candidates: list[CodeEntry]) -> CodeEntry | None:
    for item in candidates:
        if verify_code(code, item.salt, item.digest):
            return item
    return None

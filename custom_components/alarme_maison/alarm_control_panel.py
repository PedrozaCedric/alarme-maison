"""Entité alarm_control_panel d'Alarme Maison."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature as Feature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AlarmeConfigEntry
from .const import DOMAIN, VERSION
from .manager import AlarmManager

FEATURES = {
    "armed_away": Feature.ARM_AWAY,
    "armed_home": Feature.ARM_HOME,
    "armed_night": Feature.ARM_NIGHT,
    "armed_vacation": Feature.ARM_VACATION,
    "armed_custom_bypass": Feature.ARM_CUSTOM_BYPASS,
}

# Un mode seul reste accepté, comme avant la version 1.3.
MODE_LIST = vol.All(cv.ensure_list, [cv.string], vol.Length(min=1))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlarmeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée le panneau et l'action alarme_maison.arm."""
    entity_platform.async_get_current_platform().async_register_entity_service(
        "arm",
        {
            vol.Required("mode"): MODE_LIST,
            vol.Optional("code"): cv.string,
            vol.Optional("force", default=False): cv.boolean,
            vol.Optional("add", default=False): cv.boolean,
        },
        "async_arm",
    )
    entity_platform.async_get_current_platform().async_register_entity_service(
        "disarm",
        {
            vol.Optional("mode"): MODE_LIST,
            vol.Optional("code"): cv.string,
        },
        "async_disarm",
    )
    entity_platform.async_get_current_platform().async_register_entity_service(
        "test",
        {
            vol.Required("active"): cv.boolean,
            vol.Optional("code"): cv.string,
        },
        "async_test",
    )
    async_add_entities([AlarmePanel(entry)])


class AlarmePanel(AlarmControlPanelEntity):
    """Panneau d'alarme."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _unrecorded_attributes = frozenset(
        {"modes", "deadline", "since", "bypassed", "history", "integration", "silent", "test"}
    )

    def __init__(self, entry: AlarmeConfigEntry) -> None:
        self._manager: AlarmManager = entry.runtime_data
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Alarme Maison",
            entry_type=DeviceEntryType.SERVICE,
            sw_version=VERSION,
        )
        features = Feature.TRIGGER
        for key in self._manager.modes:
            # Les zones s'arment par la carte ou par alarme_maison.arm.
            features |= FEATURES.get(key, Feature(0))
        self._attr_supported_features = features
        self._attr_code_format = CodeFormat.NUMBER if self._manager.codes else None
        self._attr_code_arm_required = bool(
            self._manager.codes and self._manager.code_to_arm
        )
        self._refresh()

    def _refresh(self) -> None:
        manager = self._manager
        state = manager.state
        self._attr_alarm_state = AlarmControlPanelState(manager.ha_state)
        self._attr_changed_by = state.changed_by

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Détails utilisés par la carte."""
        manager = self._manager
        state = manager.state
        return {
            "integration": DOMAIN,
            "armed_modes": list(state.modes),
            "arming_modes": list(state.arming),
            "since": state.since if state.alarm else state.arm_since,
            "deadline": state.deadline if state.alarm else state.arm_deadline,
            "triggered_by": list(state.triggered_by),
            "refused_by": list(state.refused_by),
            "bypassed": list(state.bypassed),
            "history": [dict(item) for item in manager.history[:10]],
            "silent": list(manager.silent),
            "test": {
                "until": manager.test_until.isoformat(),
                "seen": list(manager.test_seen),
                "sensors": manager.sensors,
            }
            if manager.test_until
            else None,
            "modes": [
                {
                    "key": mode.key,
                    "name": mode.name,
                    "icon": mode.icon,
                    "open": manager.open_sensors(mode),
                    "unavailable": manager.unavailable_sensors(mode),
                }
                for mode in manager.modes.values()
            ],
        }

    async def async_added_to_hass(self) -> None:
        """S'abonne aux changements."""
        self.async_on_remove(self._manager.async_add_listener(self._changed))

    def _changed(self) -> None:
        self._refresh()
        self.async_write_ha_state()

    async def async_arm(
        self,
        mode: list[str],
        code: str | None = None,
        force: bool = False,
        add: bool = False,
    ) -> None:
        """Arme un ou plusieurs modes, avec les options « quand même » et « en plus »."""
        await self._manager.async_arm(
            mode, self.code_or_default_code(code), self._context, force, add
        )

    async def async_disarm(
        self, mode: list[str] | None = None, code: str | None = None
    ) -> None:
        """Désarme tout, ou seulement certains modes."""
        await self._manager.async_disarm(
            self.code_or_default_code(code), self._context, mode
        )

    async def async_test(self, active: bool, code: str | None = None) -> None:
        """Démarre ou termine le mode test."""
        await self._manager.async_test(
            active, self.code_or_default_code(code), self._context
        )

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        """Désarme."""
        await self._manager.async_disarm(code, self._context)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        """Mode Absent."""
        await self._manager.async_arm(["armed_away"], code, self._context)

    async def async_alarm_arm_home(self, code: str | None = None) -> None:
        """Mode Présent."""
        await self._manager.async_arm(["armed_home"], code, self._context)

    async def async_alarm_arm_night(self, code: str | None = None) -> None:
        """Mode Nuit."""
        await self._manager.async_arm(["armed_night"], code, self._context)

    async def async_alarm_arm_vacation(self, code: str | None = None) -> None:
        """Mode Vacances."""
        await self._manager.async_arm(["armed_vacation"], code, self._context)

    async def async_alarm_arm_custom_bypass(self, code: str | None = None) -> None:
        """Mode Personnalisé."""
        await self._manager.async_arm(["armed_custom_bypass"], code, self._context)

    async def async_alarm_trigger(self, code: str | None = None) -> None:
        """Bouton panique."""
        self._manager.async_trigger()

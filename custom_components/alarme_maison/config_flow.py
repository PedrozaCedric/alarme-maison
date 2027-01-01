"""Configuration dans l'interface : réglages, modes, codes et actions."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, selector
from homeassistant.helpers.script import async_validate_actions_config
from homeassistant.util import slugify

from .codes import hash_code, verify_code
from .const import (
    CONF_ACTIONS,
    CONF_ALWAYS,
    CONF_ATTEMPTS,
    CONF_BACKUP,
    CONF_CAMERA,
    CONF_CAN_ARM,
    CONF_CAN_DISARM,
    CONF_CODE,
    CONF_CODE_TO_ARM,
    CONF_CONFIRM,
    CONF_CONFIRM_WINDOW,
    CONF_DELAYED,
    CONF_DURESS,
    CONF_ENTRY_DELAY,
    CONF_EVENTS,
    CONF_EXIT_DELAY,
    CONF_HASH,
    CONF_ICON,
    CONF_IGNORE_OPEN,
    CONF_IMMEDIATE,
    CONF_MODE,
    CONF_MODES,
    CONF_NAME,
    CONF_PERSONAL,
    CONF_PHONE,
    CONF_SALT,
    CONF_SENSORS,
    CONF_SILENT,
    CONF_TRIGGER_TIME,
    CONF_USER,
    DOMAIN,
    EVENTS,
    MODES,
    NO_USER,
    SUB_ACTION,
    SUB_CAMERA,
    SUB_CODE,
    SUB_MODE,
    ZONE,
)

SENSORS = selector.EntitySelector(
    selector.EntitySelectorConfig(
        domain=["binary_sensor", "input_boolean"], multiple=True
    )
)
TEXT = selector.TextSelector()
BOOL = selector.BooleanSelector()


def _number(minimum: int, maximum: int, unit: str | None) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=1,
            mode=selector.NumberSelectorMode.BOX,
            **({"unit_of_measurement": unit} if unit else {}),
        )
    )


def _seconds(maximum: int, minimum: int = 0) -> selector.NumberSelector:
    return _number(minimum, maximum, "s")


async def _active_users(hass: HomeAssistant) -> dict[str, str]:
    """Utilisateurs de Home Assistant, triés par nom."""
    users = {
        user.id: user.name or user.id
        for user in await hass.auth.async_get_users()
        if user.is_active and not user.system_generated
    }
    return dict(sorted(users.items(), key=lambda u: u[1].lower()))


def _select(
    options: list[str], key: str, *, multiple: bool = False
) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            translation_key=key,
            multiple=multiple,
            mode=selector.SelectSelectorMode.LIST
            if multiple
            else selector.SelectSelectorMode.DROPDOWN,
        )
    )


GENERAL_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_ALWAYS, default=[]): SENSORS,
        vol.Required(CONF_TRIGGER_TIME, default=180): _seconds(3600),
        vol.Required(CONF_CODE_TO_ARM, default=True): BOOL,
        vol.Required(CONF_PERSONAL, default=True): BOOL,
        vol.Required(CONF_PHONE, default=True): BOOL,
    }
)


class AlarmeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ajout de l'intégration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Réglages généraux."""
        if user_input is not None:
            return self.async_create_entry(
                title="Alarme Maison", data={}, options=user_input
            )
        return self.async_show_form(step_id="user", data_schema=GENERAL_SCHEMA)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Réglages généraux, après coup."""
        return AlarmeOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Modes, codes et actions."""
        return {SUB_MODE: ModeFlow, SUB_CODE: CodeFlow, SUB_CAMERA: CameraFlow, SUB_ACTION: ActionFlow}


class AlarmeOptionsFlow(OptionsFlow):
    """Modification des réglages généraux."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Formulaire unique."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if len(user_input.get(CONF_CONFIRM, [])) == 1:
                errors[CONF_CONFIRM] = "confirm_two"
            else:
                return self.async_create_entry(data=user_input)
        users = await _active_users(self.hass)
        values = user_input or self.config_entry.options
        # Un compte supprimé ne doit pas bloquer le formulaire.
        values = {
            **values,
            CONF_BACKUP: [u for u in values.get(CONF_BACKUP, []) if u in users],
        }
        schema = GENERAL_SCHEMA.extend(
            {
                vol.Required(CONF_ATTEMPTS, default=3): _number(1, 10, None),
                vol.Optional(CONF_BACKUP, default=[]): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value=user_id, label=name)
                            for user_id, name in users.items()
                        ],
                        multiple=True,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(CONF_SILENT, default=5): _number(0, 1440, "min"),
                vol.Optional(CONF_CONFIRM, default=[]): SENSORS,
                vol.Required(CONF_CONFIRM_WINDOW, default=30): _seconds(600, 5),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, values),
            errors=errors,
        )


class _Flow(ConfigSubentryFlow):
    """Base : le même formulaire sert à créer et à modifier."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Création."""
        return await self._form("user", None, user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Modification."""
        return await self._form(
            "reconfigure", self._get_reconfigure_subentry(), user_input
        )

    async def _form(
        self,
        step: str,
        current: ConfigSubentry | None,
        user_input: dict[str, Any] | None,
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._convert(current, user_input, errors)
            if result and not errors:
                title, data = result
                if current:
                    return self.async_update_and_abort(
                        self._get_entry(), current, title=title, data=data
                    )
                return self.async_create_entry(title=title, data=data)
        values = user_input
        if values is None and current:
            values = {**current.data, CONF_NAME: current.title}
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                await self._schema(current), self._suggest(values or {})
            ),
            errors=errors,
        )

    def _siblings(self, current: ConfigSubentry | None) -> list[ConfigSubentry]:
        return [
            sub
            for sub in self._get_entry().subentries.values()
            if sub.subentry_type == self._subentry_type
            and (current is None or sub.subentry_id != current.subentry_id)
        ]

    def _suggest(self, values: Mapping[str, Any]) -> Mapping[str, Any]:
        return values

    async def _schema(self, current: ConfigSubentry | None) -> vol.Schema:
        raise NotImplementedError

    async def _convert(
        self,
        current: ConfigSubentry | None,
        values: dict[str, Any],
        errors: dict[str, str],
    ) -> tuple[str, dict[str, Any]] | None:
        raise NotImplementedError


class ModeFlow(_Flow):
    """Un mode d'armement."""

    async def _schema(self, current: ConfigSubentry | None) -> vol.Schema:
        fields: dict[Any, Any] = {}
        if current is None:
            used = {sub.data[CONF_MODE] for sub in self._siblings(None)}
            free = [*(key for key in MODES if key not in used), ZONE]
            fields[vol.Required(CONF_MODE, default=ZONE if used else free[0])] = _select(free, "mode")
        fields.update(
            {
                vol.Optional(CONF_NAME): TEXT,
                vol.Optional(CONF_ICON): selector.IconSelector(),
                vol.Optional(CONF_IMMEDIATE, default=[]): SENSORS,
                vol.Optional(CONF_DELAYED, default=[]): SENSORS,
                vol.Required(CONF_EXIT_DELAY, default=30): _seconds(600),
                vol.Required(CONF_ENTRY_DELAY, default=30): _seconds(600),
                vol.Required(CONF_IGNORE_OPEN, default=False): BOOL,
            }
        )
        return vol.Schema(fields)

    async def _convert(self, current, values, errors):
        data = dict(values)
        name = (data.pop(CONF_NAME, None) or "").strip()
        key = data[CONF_MODE] = current.data[CONF_MODE] if current else data[CONF_MODE]
        others = self._siblings(current)
        taken = {sub.data[CONF_MODE] for sub in others}
        if key == ZONE:
            if not name:
                errors[CONF_NAME] = "name_required"
            # Gardée telle quelle si la zone est renommée, pour les automatisations.
            base = key = f"{ZONE}_{slugify(name)}"
            number = 2
            while key in taken:
                key = f"{base}_{number}"
                number += 1
            data[CONF_MODE] = key
        elif key in taken:
            errors[CONF_MODE] = "mode_exists"
        name = name or MODES.get(key) or (current.title if current else "")
        if name.lower() in {sub.title.lower() for sub in others}:
            errors[CONF_NAME] = "name_exists"
        if set(data.get(CONF_IMMEDIATE, [])) & set(data.get(CONF_DELAYED, [])):
            errors[CONF_DELAYED] = "sensor_twice"
        if not data.get(CONF_IMMEDIATE) and not data.get(CONF_DELAYED):
            errors["base"] = "no_sensor"
        return name, data


class CodeFlow(_Flow):
    """Un code, lié ou non à un utilisateur Home Assistant."""

    def _suggest(self, values):
        # Le code saisi n'est jamais renvoyé à l'écran.
        return {k: v for k, v in values.items() if k != CONF_CODE}

    async def _schema(self, current: ConfigSubentry | None) -> vol.Schema:
        users = await _active_users(self.hass)
        options = [
            *(
                selector.SelectOptionDict(value=user_id, label=name)
                for user_id, name in users.items()
            ),
            selector.SelectOptionDict(value=NO_USER, label="— Aucun compte —"),
        ]
        user_selector = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=options, mode=selector.SelectSelectorMode.DROPDOWN
            )
        )
        code_selector = selector.TextSelector(
            selector.TextSelectorConfig(
                type=selector.TextSelectorType.PASSWORD, autocomplete="new-password"
            )
        )
        code_key = vol.Optional if current else vol.Required
        return vol.Schema(
            {
                vol.Required(CONF_USER): user_selector,
                vol.Optional(CONF_NAME): TEXT,
                code_key(CONF_CODE): code_selector,
                vol.Required(CONF_CAN_ARM, default=True): BOOL,
                vol.Required(CONF_CAN_DISARM, default=True): BOOL,
                vol.Required(CONF_DURESS, default=False): BOOL,
            }
        )

    async def _convert(self, current, values, errors):
        user_id = values[CONF_USER]
        name = (values.get(CONF_NAME) or "").strip()
        if not name:
            if user_id == NO_USER:
                errors[CONF_NAME] = "name_required"
            else:
                name = (await _active_users(self.hass)).get(user_id, "")

        code = (values.get(CONF_CODE) or "").strip()
        data = {
            CONF_USER: user_id,
            CONF_CAN_ARM: values[CONF_CAN_ARM],
            CONF_CAN_DISARM: values[CONF_CAN_DISARM] or values[CONF_DURESS],
            CONF_DURESS: values[CONF_DURESS],
        }
        if not code and current:
            data[CONF_SALT] = current.data[CONF_SALT]
            data[CONF_HASH] = current.data[CONF_HASH]
        elif not (code.isascii() and code.isdigit() and 4 <= len(code) <= 10):
            errors[CONF_CODE] = "code_format"
        else:
            others = [
                (sub.data[CONF_SALT], sub.data[CONF_HASH])
                for sub in self._siblings(current)
            ]

            def _work() -> tuple[str, str] | None:
                if any(verify_code(code, salt, digest) for salt, digest in others):
                    return None
                return hash_code(code)

            if (hashed := await self.hass.async_add_executor_job(_work)) is None:
                errors[CONF_CODE] = "code_used"
            else:
                data[CONF_SALT], data[CONF_HASH] = hashed
        return name, data


class CameraFlow(_Flow):
    """Une caméra, montrée pendant l'appel quand un de ses capteurs se déclenche."""

    async def _schema(self, current: ConfigSubentry | None) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_CAMERA): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="camera")
                ),
                vol.Required(CONF_SENSORS, default=[]): SENSORS,
            }
        )

    async def _convert(self, current, values, errors):
        if not values[CONF_SENSORS]:
            errors[CONF_SENSORS] = "no_sensor"
        taken = {e for sub in self._siblings(current) for e in sub.data[CONF_SENSORS]}
        if taken & set(values[CONF_SENSORS]):
            errors[CONF_SENSORS] = "sensor_has_camera"
        state = self.hass.states.get(values[CONF_CAMERA])
        return state.name if state else values[CONF_CAMERA], dict(values)


class ActionFlow(_Flow):
    """Une action lancée sur un ou plusieurs événements."""

    async def _schema(self, current: ConfigSubentry | None) -> vol.Schema:
        fields: dict[Any, Any] = {
            vol.Required(CONF_NAME): TEXT,
            vol.Required(CONF_EVENTS): _select(EVENTS, "event", multiple=True),
        }
        if modes := self._modes():
            fields[vol.Optional(CONF_MODES, default=[])] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(value=key, label=name)
                        for key, name in modes.items()
                    ],
                    multiple=True,
                    mode=selector.SelectSelectorMode.LIST,
                )
            )
        fields[vol.Required(CONF_ACTIONS)] = selector.ActionSelector()
        return vol.Schema(fields)

    def _modes(self) -> dict[str, str]:
        """Modes et zones configurés."""
        return {
            sub.data[CONF_MODE]: sub.title
            for sub in self._get_entry().subentries.values()
            if sub.subentry_type == SUB_MODE
        }

    def _suggest(self, values):
        # Un mode supprimé ne doit pas bloquer le formulaire.
        modes = self._modes()
        return {
            **values,
            CONF_MODES: [key for key in values.get(CONF_MODES, []) if key in modes],
        }

    async def _convert(self, current, values, errors):
        data = dict(values)
        name = data.pop(CONF_NAME).strip()
        if not name:
            errors[CONF_NAME] = "name_required"
        if not data[CONF_EVENTS]:
            errors[CONF_EVENTS] = "event_required"
        try:
            sequence = cv.SCRIPT_SCHEMA(data[CONF_ACTIONS])
            await async_validate_actions_config(self.hass, sequence)
        except Exception:  # noqa: BLE001 - toute erreur de syntaxe est montrée au même endroit
            errors[CONF_ACTIONS] = "invalid_action"
        else:
            if not sequence:
                errors[CONF_ACTIONS] = "invalid_action"
        return name, data

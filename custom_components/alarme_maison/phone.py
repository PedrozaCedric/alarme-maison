"""Appel des téléphones par l'intégration Appel Maison, si elle est installée."""

from __future__ import annotations

import importlib
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CALL_ID, DOMAIN

_LOGGER = logging.getLogger(__name__)
APPEL = "appel_maison"
RED = "#ff8a80"


def _definition(entity_id: str) -> dict[str, Any]:
    """Appel prêt à l'emploi ; il se modifie ensuite dans le panneau Appel Maison."""

    def text(ident: str, size: str, color: str = "#ffffff", **content: str) -> dict:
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

    def screen(name: str, extra: dict[str, Any]) -> dict[str, Any]:
        zones = {
            "top": [
                text(f"{name}_titre", "l", RED, text="ALARME"),
                text(f"{name}_capteur", "xl", source="capteur"),
                text(f"{name}_detail", "m", source="detail"),
            ],
            **extra,
        }
        return {
            "main": name,
            "pages": [{"id": name, "portrait": {"background": None, "zones": zones}}],
        }

    return {
        "id": CALL_ID,
        "name": "Alarme Maison",
        "priority": "critical",
        "targets": {"all": True},
        "ring": {"timeout": 60, "cooldown": 0},
        "data_sources": [
            {
                "id": "capteur",
                "kind": "template",
                "template": "{{ capteur | default('Appel de test', true) }}",
            },
            {
                "id": "detail",
                "kind": "template",
                "template": "{{ (mode_nom | default('', true) ~ ' · ').removeprefix(' · ') }}"
                "{{ now().strftime('%d.%m à %H:%M:%S') }}",
            },
            {
                "id": "annonce",
                "kind": "template",
                "template": "Alarme. {{ capteur | default('Appel de test', true) }}.",
            },
        ],
        "screens": {
            "ringing": screen("sonne", {}),
            "active": screen(
                "decroche",
                {
                    "middle": [
                        {
                            "id": "etat",
                            "columns": [
                                {
                                    "type": "entity",
                                    "id": "etat_e",
                                    "entity_id": entity_id,
                                    "show_icon": True,
                                }
                            ],
                        },
                        {
                            "id": "voix",
                            "columns": [
                                {"type": "tts", "id": "voix_t", "source": "annonce"}
                            ],
                        },
                    ],
                    "bottom": [
                        {
                            "id": "boutons",
                            "columns": [
                                {
                                    "type": "button",
                                    "id": "desarmer_b",
                                    "action_id": "desarmer",
                                    "icon": "mdi:shield-off",
                                    "color": "#2e7d32",
                                }
                            ],
                        }
                    ],
                },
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


class PhoneCaller:
    """Lance et arrête l'appel ; ne fait rien sans Appel Maison."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self.entry_id = entry_id

    async def async_prepare(self) -> bool:
        """Crée l'appel « Alarme Maison » s'il n'existe pas ; vrai s'il est prêt."""
        entries = self.hass.config_entries.async_loaded_entries(APPEL)
        if not entries:
            return False
        try:
            store = entries[0].runtime_data.store
            if CALL_ID in store.definitions:
                return True
            entity_id = er.async_get(self.hass).async_get_entity_id(
                "alarm_control_panel", DOMAIN, self.entry_id
            )
            validation = importlib.import_module(
                f"custom_components.{APPEL}.validation"
            )
            store.async_set_definition(
                await validation.async_validate_definition(
                    self.hass, _definition(entity_id)
                )
            )
        except Exception:
            _LOGGER.exception("Impossible de créer l'appel dans Appel Maison")
            return False
        return True

    async def async_call(self, variables: dict[str, Any]) -> None:
        """Fait sonner les téléphones."""
        if await self.async_prepare():
            await self._service("trigger_call", {"variables": variables})

    async def async_cancel(self) -> None:
        """Arrête la sonnerie."""
        if self.hass.config_entries.async_loaded_entries(APPEL):
            await self._service("cancel_call", {})

    async def _service(self, name: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(
                APPEL, name, {"call_id": CALL_ID, **data}, blocking=True
            )
        except Exception:
            _LOGGER.exception("Appel Maison : échec de %s", name)

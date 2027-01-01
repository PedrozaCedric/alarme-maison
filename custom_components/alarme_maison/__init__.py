"""Alarme Maison : alarme simple avec modes, capteurs, codes par utilisateur et actions."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, STATIC_URL, VERSION
from .manager import AlarmManager, async_remove_store

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.ALARM_CONTROL_PANEL]

type AlarmeConfigEntry = ConfigEntry[AlarmManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Sert la carte et la charge dans l'interface."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), False)]
    )
    add_extra_js_url(hass, f"{STATIC_URL}/alarme-maison-card.js?v={VERSION}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AlarmeConfigEntry) -> bool:
    """Démarre l'alarme."""
    # En premier : un changement fait pendant la mise en route ne doit pas être perdu.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    manager = AlarmManager(hass, entry)
    await manager.async_load()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    manager.async_start()
    return True


async def _async_reload(hass: HomeAssistant, entry: AlarmeConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AlarmeConfigEntry) -> bool:
    """Arrête l'alarme (son état est conservé)."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: AlarmeConfigEntry) -> None:
    """Efface l'état enregistré."""
    await async_remove_store(hass)

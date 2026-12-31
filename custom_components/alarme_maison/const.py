"""Constantes d'Alarme Maison."""

from typing import Final

DOMAIN: Final = "alarme_maison"
VERSION: Final = "1.1.0"
STATIC_URL: Final = "/alarme_maison_static"
BUS_EVENT: Final = "alarme_maison_evenement"

SUB_MODE: Final = "mode"
SUB_CODE: Final = "code"
SUB_ACTION: Final = "action"

# Réglages généraux
CONF_ALWAYS: Final = "always_sensors"
CONF_TRIGGER_TIME: Final = "trigger_time"
CONF_CODE_TO_ARM: Final = "code_to_arm"
CONF_PERSONAL: Final = "personal_codes"
CONF_PHONE: Final = "phone_call"

# Appel créé dans Appel Maison
CALL_ID: Final = "alarme_maison"

# Alarmes gardées dans l'historique
HISTORY_SIZE: Final = 20

# Mode
CONF_MODE: Final = "mode"
CONF_NAME: Final = "name"
CONF_IMMEDIATE: Final = "immediate_sensors"
CONF_DELAYED: Final = "delayed_sensors"
CONF_EXIT_DELAY: Final = "exit_delay"
CONF_ENTRY_DELAY: Final = "entry_delay"
CONF_IGNORE_OPEN: Final = "ignore_open"

# Code
CONF_USER: Final = "user_id"
NO_USER: Final = "none"
CONF_CODE: Final = "code"
CONF_HASH: Final = "hash"
CONF_SALT: Final = "salt"
CONF_CAN_ARM: Final = "can_arm"
CONF_CAN_DISARM: Final = "can_disarm"

# Action
CONF_EVENTS: Final = "events"
CONF_MODES: Final = "modes"
CONF_ACTIONS: Final = "actions"

MODES: Final = {
    "armed_away": "Absent",
    "armed_home": "Présent",
    "armed_night": "Nuit",
    "armed_vacation": "Vacances",
    "armed_custom_bypass": "Personnalisé",
}

EV_ARMING: Final = "arming"
EV_ARMED: Final = "armed"
EV_REFUSED: Final = "refused"
EV_PENDING: Final = "pending"
EV_TRIGGERED: Final = "triggered"
EV_ENDED: Final = "ended"
EV_DISARMED: Final = "disarmed"
EV_WRONG_CODE: Final = "wrong_code"
EVENTS: Final = [
    EV_TRIGGERED,
    EV_ENDED,
    EV_PENDING,
    EV_ARMING,
    EV_ARMED,
    EV_DISARMED,
    EV_REFUSED,
    EV_WRONG_CODE,
]

# Capteurs qui bougent quand on quitte la maison : jamais bloquants à l'armement,
# simplement ignorés jusqu'à leur retour au repos.
MOTION_CLASSES: Final = {
    "motion",
    "moving",
    "occupancy",
    "presence",
    "sound",
    "vibration",
}

MAX_FAILURES: Final = 5
LOCK_SECONDS: Final = 60

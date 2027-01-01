"""Constantes d'Alarme Maison."""

from typing import Final

DOMAIN: Final = "alarme_maison"
VERSION: Final = "1.4.0"
STATIC_URL: Final = "/alarme_maison_static"
BUS_EVENT: Final = "alarme_maison_evenement"

SUB_MODE: Final = "mode"
SUB_CODE: Final = "code"
SUB_ACTION: Final = "action"
SUB_CAMERA: Final = "camera"

# Réglages généraux
CONF_ALWAYS: Final = "always_sensors"
CONF_TRIGGER_TIME: Final = "trigger_time"
CONF_CODE_TO_ARM: Final = "code_to_arm"
CONF_PERSONAL: Final = "personal_codes"
CONF_PHONE: Final = "phone_call"
CONF_ATTEMPTS: Final = "call_attempts"
CONF_BACKUP: Final = "backup_users"
CONF_SILENT: Final = "silent_delay"
CONF_CONFIRM: Final = "confirm_sensors"
CONF_CONFIRM_WINDOW: Final = "confirm_window"

# Appels créés dans Appel Maison
CALL_ID: Final = "alarme_maison"
CALL_CAMERA: Final = "alarme_maison_camera"
CALL_BACKUP: Final = "alarme_maison_secours"
CALL_BACKUP_CAMERA: Final = "alarme_maison_secours_camera"
CALL_DURESS: Final = "alarme_maison_contrainte"
CALL_PAUSE: Final = 5

# Durée maximale du mode test (minutes)
TEST_MINUTES: Final = 30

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
CONF_DURESS: Final = "duress"

# Caméra
CONF_CAMERA: Final = "camera"
CONF_SENSORS: Final = "sensors"

# Action
CONF_EVENTS: Final = "events"
CONF_MODES: Final = "modes"
CONF_ACTIONS: Final = "actions"

# Zone libre : autant qu'on veut. Sa clé est « zone_ » suivi de son premier nom.
ZONE: Final = "zone"
CONF_ICON: Final = "icon"

MODES: Final = {
    "armed_away": "Absent",
    "armed_home": "Présent",
    "armed_night": "Nuit",
    "armed_vacation": "Vacances",
    "armed_custom_bypass": "Personnalisé",
}

# Plusieurs modes armés : Home Assistant n'affiche qu'un état, le premier d'ici.
PRIORITY: Final = [
    "armed_away",
    "armed_vacation",
    "armed_night",
    "armed_home",
    "armed_custom_bypass",
]

EV_ARMING: Final = "arming"
EV_ARMED: Final = "armed"
EV_REFUSED: Final = "refused"
EV_PENDING: Final = "pending"
EV_TRIGGERED: Final = "triggered"
EV_ENDED: Final = "ended"
EV_DISARMED: Final = "disarmed"
EV_WRONG_CODE: Final = "wrong_code"
EV_SUSPECT: Final = "suspect"
EV_SILENT: Final = "silent"
EV_DURESS: Final = "duress"
EVENTS: Final = [
    EV_TRIGGERED,
    EV_ENDED,
    EV_PENDING,
    EV_ARMING,
    EV_ARMED,
    EV_DISARMED,
    EV_REFUSED,
    EV_WRONG_CODE,
    EV_SUSPECT,
    EV_SILENT,
    EV_DURESS,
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

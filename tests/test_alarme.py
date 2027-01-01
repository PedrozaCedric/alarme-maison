from datetime import timedelta
import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry, MockUser, async_capture_events, async_fire_time_changed, async_mock_service)
from custom_components.alarme_maison.codes import hash_code

E = "alarm_control_panel.alarme_maison"
D = "alarme_maison"

@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations): ...

@pytest.fixture(autouse=True)
async def _http(hass):
    from unittest.mock import AsyncMock, MagicMock
    hass.http = MagicMock(); hass.http.async_register_static_paths = AsyncMock()
    hass.config.components |= {"http", "frontend"}
    hass.data["frontend_extra_module_url"] = MagicMock()

def sub(kind, title, **data):
    return ConfigSubentryData(data=data, subentry_type=kind, title=title, unique_id=None)

def code(name, value, user=None, **kw):
    salt, h = hash_code(value)
    return sub("code", name, user_id=user or "none", salt=salt, hash=h,
               can_arm=kw.get("arm", True), can_disarm=kw.get("disarm", True))

def away(**kw):
    return sub("mode", "Absent", **{"mode": "armed_away", "immediate_sensors": ["binary_sensor.window"],
        "delayed_sensors": ["binary_sensor.door", "binary_sensor.motion"], "exit_delay": 30, "entry_delay": 20, "ignore_open": False, **kw})

def off(hass):
    hass.states.async_set("binary_sensor.window", "off", {"device_class": "window", "friendly_name": "Fenêtre"})
    hass.states.async_set("binary_sensor.door", "off", {"device_class": "door"})
    hass.states.async_set("binary_sensor.motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.smoke", "off", {"device_class": "smoke"})

def on(hass, n, cls="door"):
    hass.states.async_set(f"binary_sensor.{n}", "on", {"device_class": cls})

async def setup(hass, subs, **opts):
    off(hass)
    entry = MockConfigEntry(domain=D, title="Alarme Maison", options={"always_sensors": ["binary_sensor.smoke"], "trigger_time": 60,
        "code_to_arm": True, "personal_codes": True, **opts}, subentries_data=subs)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry

async def call(hass, svc, user=None, domain="alarm_control_panel", **data):
    await hass.services.async_call(domain, svc, {"entity_id": E, **data}, blocking=True, context=Context(user_id=user))
    await hass.async_block_till_done()

def st(hass): return hass.states.get(E).state
async def go(hass, freezer, s):
    freezer.tick(timedelta(seconds=s)); async_fire_time_changed(hass); await hass.async_block_till_done()

async def test_cycle_and_actions(hass, freezer):
    calls = async_mock_service(hass, "test", "go")
    act = sub("action", "Tout", events=["triggered", "ended", "disarmed", "armed", "pending"], modes=[],
              actions=[{"action": "test.go", "data": {"m": "{{ evenement }}|{{ mode_nom }}|{{ capteur }}|{{ utilisateur }}"}}])
    await setup(hass, [away(), code("Cédric", "1234"), act])
    with pytest.raises(HomeAssistantError): await call(hass, "alarm_arm_away")
    await call(hass, "alarm_arm_away", code="1234")
    assert st(hass) == "arming"
    on(hass, "door"); on(hass, "motion", "motion"); await hass.async_block_till_done()
    assert st(hass) == "arming"
    hass.states.async_set("binary_sensor.door", "off", {"device_class": "door"})
    await go(hass, freezer, 31)
    assert st(hass) == "armed_away"
    assert hass.states.get(E).attributes["bypassed"] == ["binary_sensor.motion"]
    on(hass, "door"); await hass.async_block_till_done()
    assert st(hass) == "pending"
    await go(hass, freezer, 21)
    assert st(hass) == "triggered"
    await go(hass, freezer, 61)
    assert st(hass) == "armed_away"
    on(hass, "window", "window"); await hass.async_block_till_done()
    assert st(hass) == "triggered"
    with pytest.raises(ServiceValidationError): await call(hass, "alarm_disarm", code="9999")
    with pytest.raises(ServiceValidationError): await call(hass, "alarm_disarm")
    assert st(hass) == "triggered"
    await call(hass, "alarm_disarm", code="1234")
    assert st(hass) == "disarmed"
    ms = [c.data["m"] for c in calls]
    assert ms == ["armed|Absent||Cédric", "pending|Absent|door|Cédric", "triggered|Absent|door|Cédric", "ended|Absent|door|Cédric",
                  "triggered|Absent|window|Cédric", "disarmed|Absent|window|Cédric"], ms

async def test_users(hass):
    a = MockUser(name="A").add_to_hass(hass); b = MockUser(name="B").add_to_hass(hass); tab = MockUser(name="Tab").add_to_hass(hass)
    [u.mock_policy({"entities": True}) for u in (a, b, tab)]
    await setup(hass, [away(exit_delay=0), code("A", "1111", a.id), code("B", "2222", b.id, disarm=False), code("Voisin", "3333")])
    with pytest.raises(ServiceValidationError): await call(hass, "alarm_arm_away", a.id, code="2222")
    await call(hass, "alarm_arm_away", b.id, code="2222"); assert st(hass) == "armed_away"
    with pytest.raises(ServiceValidationError) as x: await call(hass, "alarm_disarm", b.id, code="2222")
    assert x.value.translation_key == "not_allowed"
    await call(hass, "alarm_disarm", tab.id, code="3333")
    assert hass.states.get(E).attributes["changed_by"] == "Voisin"
    a.is_active = False
    with pytest.raises(ServiceValidationError): await call(hass, "alarm_arm_away", tab.id, code="1111")

async def test_lockout(hass, freezer):
    await setup(hass, [away(exit_delay=0), code("A", "1111")])
    for _ in range(5):
        with pytest.raises(ServiceValidationError): await call(hass, "alarm_arm_away", code="0000")
    with pytest.raises(ServiceValidationError) as x: await call(hass, "alarm_arm_away", code="1111")
    assert x.value.translation_key == "locked"
    await go(hass, freezer, 61)
    await call(hass, "alarm_arm_away", code="1111"); assert st(hass) == "armed_away"

async def test_open_refused_force(hass, freezer):
    ev = async_capture_events(hass, "alarme_maison_evenement")
    await setup(hass, [away(), code("A", "1111")])
    on(hass, "window", "window")
    with pytest.raises(ServiceValidationError) as x: await call(hass, "arm", domain=D, mode="armed_away", code="1111")
    assert x.value.translation_key == "sensors_open"; assert st(hass) == "disarmed"
    assert ev[-1].data["evenement"] == "refused"
    await call(hass, "arm", domain=D, mode="armed_away", code="1111", force=True)
    await go(hass, freezer, 31); assert st(hass) == "armed_away"
    off(hass); await hass.async_block_till_done(); assert st(hass) == "armed_away"
    on(hass, "window", "window"); await hass.async_block_till_done(); assert st(hass) == "triggered"
    await call(hass, "alarm_disarm", code="1111"); off(hass)
    await call(hass, "alarm_arm_away", code="1111"); on(hass, "door")
    await go(hass, freezer, 31); assert st(hass) == "disarmed"
    assert hass.states.get(E).attributes["refused_by"] == ["binary_sensor.door"]

async def test_always_and_switch(hass, freezer):
    home = sub("mode", "Présent", mode="armed_home", immediate_sensors=["binary_sensor.window"], delayed_sensors=[], exit_delay=0, entry_delay=0)
    await setup(hass, [away(exit_delay=0), home, code("A", "1111")], code_to_arm=False)
    on(hass, "smoke", "smoke"); await hass.async_block_till_done(); assert st(hass) == "triggered"
    await go(hass, freezer, 61); assert st(hass) == "disarmed"
    await call(hass, "alarm_arm_away"); assert st(hass) == "armed_away"
    with pytest.raises(ServiceValidationError): await call(hass, "alarm_arm_home")
    assert st(hass) == "armed_away"
    await call(hass, "alarm_arm_home", code="1111"); assert st(hass) == "armed_home"
    await call(hass, "alarm_trigger"); assert st(hass) == "triggered"
    with pytest.raises(ServiceValidationError): await call(hass, "alarm_arm_away", code="1111")

async def test_reload_keeps_state(hass, freezer):
    entry = await setup(hass, [away(exit_delay=0)])
    await call(hass, "alarm_arm_away"); on(hass, "door"); await hass.async_block_till_done(); assert st(hass) == "pending"
    assert await hass.config_entries.async_unload(entry.entry_id); await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=100))
    assert await hass.config_entries.async_setup(entry.entry_id); await hass.async_block_till_done()
    await go(hass, freezer, 1); assert st(hass) == "triggered"
    assert await hass.config_entries.async_remove(entry.entry_id)

async def test_siren_loop_stops(hass):
    calls = async_mock_service(hass, "test", "go")
    act = sub("action", "Boucle", events=["triggered"], modes=["armed_away"], actions=[{"action": "test.go"}, {"delay": 500}, {"action": "test.go"}])
    entry = await setup(hass, [away(exit_delay=0), act])
    await call(hass, "alarm_arm_away"); on(hass, "window")
    for _ in range(5): await __import__("asyncio").sleep(0)
    assert st(hass) == "triggered" and len(calls) == 1
    s = entry.runtime_data.actions[0].script; assert s.is_running
    await call(hass, "alarm_disarm"); assert not s.is_running and len(calls) == 1

async def test_flows(hass):
    r = await hass.config_entries.flow.async_init(D, context={"source": "user"})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"trigger_time": 90, "code_to_arm": True, "personal_codes": True})
    assert r["type"] == "create_entry"; entry = r["result"]; await hass.async_block_till_done()
    f = hass.config_entries.subentries
    async def add(kind, data):
        r = await f.async_init((entry.entry_id, kind), context={"source": "user"})
        r = await f.async_configure(r["flow_id"], data); await hass.async_block_till_done(); return r
    m = {"mode": "armed_away", "immediate_sensors": ["binary_sensor.window"], "delayed_sensors": [], "exit_delay": 0, "entry_delay": 0, "ignore_open": False}
    assert (await add("mode", m))["title"] == "Absent"
    assert (await add("mode", {**m, "mode": "armed_home", "immediate_sensors": []}))["errors"] == {"base": "no_sensor"}
    c = {"user_id": "none", "name": "Voisin", "code": "4321", "can_arm": True, "can_disarm": True, "duress": False}
    assert (await add("code", {**c, "code": "12"}))["errors"] == {"code": "code_format"}
    assert (await add("code", c))["type"] == "create_entry"
    assert (await add("code", c))["errors"] == {"code": "code_used"}
    assert "4321" not in str(entry.as_dict())
    assert (await add("action", {"name": "x", "events": ["triggered"], "modes": [], "actions": [{"zz": 1}]}))["errors"] == {"actions": "invalid_action"}
    assert (await add("action", {"name": "x", "events": ["triggered"], "modes": [], "actions": [{"action": "siren.turn_on"}]}))["type"] == "create_entry"
    s = next(s for s in entry.subentries.values() if s.subentry_type == "code")
    r = await f.async_init((entry.entry_id, "code"), context={"source": "reconfigure", "subentry_id": s.subentry_id})
    r = await f.async_configure(r["flow_id"], {"user_id": "none", "name": "Voisine", "can_arm": True, "can_disarm": True, "duress": False})
    assert r["reason"] == "reconfigure_successful"; await hass.async_block_till_done()
    await call(hass, "alarm_arm_away", code="4321"); assert hass.states.get(E).attributes["changed_by"] == "Voisine"
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"trigger_time": 10, "code_to_arm": False, "personal_codes": True})
    await hass.async_block_till_done(); assert entry.runtime_data.trigger_time == 10; assert st(hass) == "armed_away"

async def test_history(hass, freezer, hass_storage):
    entry = await setup(hass, [away(exit_delay=0), code("Cédric", "1111")])
    await call(hass, "alarm_arm_away", code="1111")
    on(hass, "window", "window"); await hass.async_block_till_done(); on(hass, "door"); await hass.async_block_till_done()
    await call(hass, "alarm_disarm", code="1111")
    h = hass.states.get(E).attributes["history"]
    assert len(h) == 1 and h[0]["sensors"][0] == "window" and len(h[0]["sensors"]) == 2 and h[0]["by"] == "Cédric" and h[0]["mode"] == "Absent"
    off(hass); await call(hass, "alarm_trigger"); await go(hass, freezer, 61)
    assert await hass.config_entries.async_reload(entry.entry_id); await hass.async_block_till_done()
    h = hass.states.get(E).attributes["history"]
    assert len(h) == 2 and h[0]["sensors"] == [] and h[0]["end"] and h[0]["by"] is None


async def test_phone_call(hass, monkeypatch):
    """Avec la vraie intégration Appel Maison, si elle est à côté (sinon test sauté)."""
    pytest.importorskip("custom_components.appel_maison")
    from unittest.mock import AsyncMock
    from custom_components.appel_maison.models import Device
    from custom_components.appel_maison.push import PushClient
    monkeypatch.setattr("custom_components.appel_maison.async_register_frontend", AsyncMock())
    monkeypatch.setattr("custom_components.appel_maison.async_register_panel", AsyncMock())
    monkeypatch.setattr("custom_components.appel_maison.async_remove_panel", lambda h: None)
    pushed = AsyncMock(); monkeypatch.setattr(PushClient, "async_push_many", pushed)
    monkeypatch.setattr(PushClient, "can_push", lambda s, d: True)
    app = MockConfigEntry(domain="appel_maison", data={}); app.add_to_hass(hass)
    assert await hass.config_entries.async_setup(app.entry_id)
    user = MockUser(name="Cédric").add_to_hass(hass); user.mock_policy({"entities": True})
    import inspect
    fields = {"id": "p1", "user_id": user.id, "name": "Tel"}
    for n, p in inspect.signature(Device).parameters.items():
        if p.default is p.empty and n not in fields: fields[n] = {} if "dict" in str(p.annotation) else "x"
    app.runtime_data.store.devices["p1"] = Device(**fields)
    monkeypatch.setattr(app.runtime_data.devices, "_active", lambda: list(app.runtime_data.store.devices.values()))
    entry = await setup(hass, [away(exit_delay=0), code("Cédric", "1111", user.id)])
    d = app.runtime_data.store.definitions["alarme_maison"]; assert d["priority"] == "critical"
    await call(hass, "alarm_arm_away", code="1111")
    on(hass, "window", "window"); await hass.async_block_till_done()
    calls = app.runtime_data.calls
    c = next(c for c in calls.calls.values() if c.is_active)
    assert c.data["capteur"] == "window" and c.data["detail"].startswith("Absent · "), c.data
    assert c.device_ids == {"p1"}
    texts = pushed.call_args_list[-1].args[2]["texts"]; assert texts["capteur"] == "window"
    dev = app.runtime_data.store.devices["p1"]
    await calls.async_answer(c, dev)
    with pytest.raises(ServiceValidationError): await calls.async_run_action(c, dev, "desarmer", "9999")
    assert st(hass) == "triggered" and c.is_active
    await calls.async_run_action(c, dev, "desarmer", "1111"); await hass.async_block_till_done()
    assert st(hass) == "disarmed" and not c.is_active
    # Modifié dans le panneau : jamais écrasé.
    d["name"] = "Perso"; assert await hass.config_entries.async_reload(entry.entry_id); await hass.async_block_till_done()
    assert app.runtime_data.store.definitions["alarme_maison"]["name"] == "Perso"
    # Désarmement ailleurs : la sonnerie s'arrête.
    off(hass); await call(hass, "alarm_trigger")
    c = next(c for c in calls.calls.values() if c.is_active); assert c.data["capteur"] == "Déclenchée à la main"
    await call(hass, "alarm_disarm", code="1111"); assert not c.is_active
    assert await hass.config_entries.async_unload(app.entry_id)


def names(ev): return [e.data["evenement"] for e in ev]

async def test_double_detection(hass, freezer):
    ev = async_capture_events(hass, "alarme_maison_evenement")
    m = away(exit_delay=0, immediate_sensors=["binary_sensor.window", "binary_sensor.motion", "binary_sensor.m2"], delayed_sensors=["binary_sensor.door"])
    hass.states.async_set("binary_sensor.m2", "off", {"device_class": "motion"})
    await setup(hass, [m], confirm_sensors=["binary_sensor.motion", "binary_sensor.m2"], confirm_window=30)
    await call(hass, "alarm_arm_away")
    async def pulse(n, back=True):
        on(hass, n, "motion"); await hass.async_block_till_done()
        if back: hass.states.async_set(f"binary_sensor.{n}", "off", {"device_class": "motion"}); await hass.async_block_till_done()
    await pulse("motion"); assert st(hass) == "armed_away" and names(ev)[-1] == "suspect"
    await pulse("motion"); assert st(hass) == "armed_away"
    await go(hass, freezer, 31); await pulse("m2"); assert st(hass) == "armed_away"
    await go(hass, freezer, 5); await pulse("motion"); assert st(hass) == "triggered"
    assert hass.states.get(E).attributes["triggered_by"] == ["binary_sensor.m2", "binary_sensor.motion"]
    await call(hass, "alarm_disarm"); await call(hass, "alarm_arm_away")
    # Encore actif longtemps après : confirme aussi.
    await pulse("motion", back=False); await go(hass, freezer, 100); await pulse("m2"); assert st(hass) == "triggered"
    await call(hass, "alarm_disarm"); off(hass)
    # L'autre capteur est en panne : un seul suffit.
    hass.states.async_set("binary_sensor.m2", "unavailable"); await call(hass, "alarm_arm_away")
    await pulse("motion"); assert st(hass) == "triggered"
    await call(hass, "alarm_disarm"); await call(hass, "alarm_arm_away")
    on(hass, "window", "window"); await hass.async_block_till_done(); assert st(hass) == "triggered"

async def test_silent_sensor(hass, freezer):
    ev = async_capture_events(hass, "alarme_maison_evenement")
    await setup(hass, [away(exit_delay=0)], silent_delay=5)
    def dead(n): hass.states.async_set(f"binary_sensor.{n}", "unavailable")
    dead("window"); await hass.async_block_till_done(); await go(hass, freezer, 301)
    assert "silent" not in names(ev)  # désarmée : pas d'alerte
    await call(hass, "alarm_arm_away"); await go(hass, freezer, 299); assert "silent" not in names(ev)
    dead("door"); await go(hass, freezer, 2)
    assert ev[-1].data["evenement"] == "silent" and ev[-1].data["capteurs"] == ["binary_sensor.window"]
    await go(hass, freezer, 301); assert ev[-1].data["capteurs"] == ["binary_sensor.door"]
    assert len(hass.states.get(E).attributes["silent"]) == 2
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications as notes
    assert "alarme_maison_silent" in notes(hass)
    off(hass); await hass.async_block_till_done()
    assert hass.states.get(E).attributes["silent"] == [] and "alarme_maison_silent" not in notes(hass)
    dead("smoke"); await call(hass, "alarm_disarm"); await go(hass, freezer, 302); assert ev[-1].data["capteurs"] == ["binary_sensor.smoke"]

async def test_test_mode(hass, freezer):
    await setup(hass, [away(exit_delay=0), code("A", "1111")])
    with pytest.raises(HomeAssistantError): await call(hass, "test", domain=D, active=True)
    await call(hass, "test", domain=D, active=True, code="1111")
    for n in ("smoke", "window"): on(hass, n, n)
    await hass.async_block_till_done()
    t = hass.states.get(E).attributes["test"]
    assert st(hass) == "disarmed" and t["seen"] == ["binary_sensor.smoke", "binary_sensor.window"] and len(t["sensors"]) == 4
    hass.states.async_set("binary_sensor.smoke", "off"); await go(hass, freezer, 1801)
    assert hass.states.get(E).attributes["test"] is None and st(hass) == "disarmed"
    await call(hass, "test", domain=D, active=True, code="1111"); on(hass, "smoke", "smoke"); await hass.async_block_till_done()
    await call(hass, "test", domain=D, active=False); assert st(hass) == "triggered"
    with pytest.raises(ServiceValidationError): await call(hass, "test", domain=D, active=True, code="1111")
    await call(hass, "alarm_disarm", code="1111"); off(hass)
    await call(hass, "test", domain=D, active=True, code="1111"); await call(hass, "alarm_arm_away", code="1111")
    assert hass.states.get(E).attributes["test"] is None and st(hass) == "armed_away"


@pytest.fixture
async def appel(hass, monkeypatch):
    pytest.importorskip("custom_components.appel_maison")
    from unittest.mock import AsyncMock
    from custom_components.appel_maison.models import Device
    from custom_components.appel_maison.push import PushClient
    for n in ("async_register_frontend", "async_register_panel"): monkeypatch.setattr(f"custom_components.appel_maison.{n}", AsyncMock())
    monkeypatch.setattr("custom_components.appel_maison.async_remove_panel", lambda h: None)
    monkeypatch.setattr(PushClient, "async_push_many", AsyncMock()); monkeypatch.setattr(PushClient, "can_push", lambda s, d: True)
    app = MockConfigEntry(domain="appel_maison", data={}); app.add_to_hass(hass)
    assert await hass.config_entries.async_setup(app.entry_id)
    rt = app.runtime_data; monkeypatch.setattr(rt.devices, "_active", lambda: list(rt.store.devices.values()))
    rt.users = {}
    for n in ("cedric", "voisin"):
        u = MockUser(name=n).add_to_hass(hass); u.mock_policy({"entities": True}); rt.users[n] = u
        rt.store.devices[n] = Device(n, u.id, n, "android", "1", "k", "r")
    rt.active = lambda: [c for c in rt.calls.calls.values() if c.is_active]
    yield rt
    assert await hass.config_entries.async_unload(app.entry_id)

async def test_recall_backup_camera(hass, freezer, appel):
    u = appel.users
    cam = sub("camera", "Cam", camera="camera.garage", sensors=["binary_sensor.window"])
    await setup(hass, [away(exit_delay=0), code("Cédric", "1111", u["cedric"].id), cam], call_attempts=2, backup_users=[u["voisin"].id])
    defs = appel.store.definitions
    assert set(defs) == {"alarme_maison", "alarme_maison_camera", "alarme_maison_secours", "alarme_maison_secours_camera"}
    defs["alarme_maison"]["targets"] = {"all": False, "device_ids": ["cedric"], "user_ids": []}  # choisi dans le panneau
    await call(hass, "alarm_arm_away", code="1111"); on(hass, "window", "window"); await hass.async_block_till_done()
    seq = []
    for _ in range(4):
        (c,) = appel.active(); seq.append((c.definition_id, sorted(c.device_ids))); assert c.overrides == {"camera_entity": "camera.garage"}
        await go(hass, freezer, 61); await go(hass, freezer, 6)
    assert seq == [("alarme_maison_camera", ["cedric"])] * 2 + [("alarme_maison_secours_camera", ["voisin"])] * 2
    assert not appel.active(); assert st(hass) == "armed_away"
    # Sans caméra ; refusé : tout de suite les secours ; décroché : plus de rappel.
    on(hass, "door"); await hass.async_block_till_done(); await go(hass, freezer, 21)
    (c,) = appel.active(); assert c.definition_id == "alarme_maison"
    await appel.calls.async_decline(c, appel.store.devices["cedric"]); await go(hass, freezer, 6)
    (c,) = appel.active(); assert c.definition_id == "alarme_maison_secours"
    await appel.calls.async_answer(c, appel.store.devices["voisin"]); await hass.async_block_till_done()
    await appel.calls.async_hangup(c, appel.store.devices["voisin"]); await go(hass, freezer, 70); assert not appel.active()
    # Désarmée entre deux rappels : plus rien ne sonne.
    await call(hass, "alarm_disarm", code="1111"); off(hass)
    await call(hass, "alarm_trigger"); await go(hass, freezer, 60)
    await call(hass, "alarm_disarm", code="1111"); await go(hass, freezer, 10); assert not appel.active()

async def test_duress(hass, freezer, appel):
    u = appel.users
    salt, h = hash_code("9111")
    dur = sub("code", "Cédric", user_id=u["cedric"].id, salt=salt, hash=h, can_arm=True, can_disarm=True, duress=True)
    ev = async_capture_events(hass, "alarme_maison_evenement")
    await setup(hass, [away(exit_delay=0), code("Cédric", "1111", u["cedric"].id), dur], backup_users=[x.id for x in u.values()], call_attempts=1)
    await call(hass, "alarm_arm_away", u["cedric"].id, code="1111"); assert "duress" not in names(ev)
    on(hass, "window", "window"); await hass.async_block_till_done(); assert appel.active()[0].definition_id == "alarme_maison"
    await call(hass, "alarm_disarm", u["cedric"].id, code="9111")
    assert st(hass) == "disarmed" and hass.states.get(E).attributes["changed_by"] == "Cédric"
    (c,) = appel.active(); assert c.definition_id == "alarme_maison_contrainte" and c.device_ids == {"voisin"} and c.data["qui"] == "Cédric"
    assert "duress" in names(ev) and "9111" not in str(hass.states.get(E).attributes) and "duress" not in str(hass.states.get(E).as_dict())

async def test_flows_120(hass):
    entry = await setup(hass, [away()])
    f = hass.config_entries.subentries
    async def add(kind, data):
        r = await f.async_init((entry.entry_id, kind), context={"source": "user"})
        r = await f.async_configure(r["flow_id"], data); await hass.async_block_till_done(); return r
    c = {"camera": "camera.x", "sensors": ["binary_sensor.window"]}
    assert (await add("camera", {**c, "sensors": []}))["errors"]; assert (await add("camera", c))["type"] == "create_entry"
    assert (await add("camera", c))["errors"] == {"sensors": "sensor_has_camera"}
    r = await add("code", {"user_id": "none", "name": "X", "code": "4444", "can_arm": True, "can_disarm": False, "duress": True})
    assert r["type"] == "create_entry" and r["data"]["can_disarm"]
    r = await hass.config_entries.options.async_init(entry.entry_id)
    base = {"trigger_time": 60, "code_to_arm": True, "personal_codes": True, "phone_call": True, "call_attempts": 2, "silent_delay": 3, "confirm_window": 20}
    r = await hass.config_entries.options.async_configure(r["flow_id"], {**base, "confirm_sensors": ["binary_sensor.motion"]}); assert r["errors"] == {"confirm_sensors": "confirm_two"}
    r = await hass.config_entries.options.async_configure(r["flow_id"], base); assert r["type"] == "create_entry"
    await hass.async_block_till_done(); assert entry.runtime_data.cameras == {"binary_sensor.window": "camera.x"}


def zone(key, name, sensor, **kw):
    return sub("mode", name, **{"mode": key, "immediate_sensors": [f"binary_sensor.{sensor}"], "delayed_sensors": [], "exit_delay": 0, "entry_delay": 0, "ignore_open": False, **kw})

def at(hass, k): return hass.states.get(E).attributes[k]

async def test_several_modes(hass, freezer):
    hass.states.async_set("binary_sensor.garage", "off", {"device_class": "door"})
    calls = async_mock_service(hass, "test", "go")
    act = sub("action", "Garage", events=["triggered", "ended"], modes=["armed_custom_bypass"], actions=[{"action": "test.go", "data": {"m": "{{ evenement }}|{{ mode_nom }}"}}])
    ev = async_capture_events(hass, "alarme_maison_evenement")
    await setup(hass, [zone("armed_night", "Nuit", "window"), zone("armed_custom_bypass", "Garage", "garage"), zone("armed_home", "Jardin", "motion", exit_delay=20), code("A", "1111"), act])
    await call(hass, "arm", domain=D, mode=["armed_custom_bypass", "armed_night"], code="1111")
    assert st(hass) == "armed_night" and at(hass, "armed_modes") == ["armed_night", "armed_custom_bypass"]
    assert ev[-1].data["mode_nom"] == "Nuit + Garage"
    # Ajout avec délai de sortie : les autres protègent toujours.
    await call(hass, "arm", domain=D, mode="armed_home", code="1111", add=True)
    assert st(hass) == "armed_night" and at(hass, "arming_modes") == ["armed_home"] and at(hass, "deadline")
    on(hass, "garage"); await hass.async_block_till_done(); assert st(hass) == "triggered"
    assert at(hass, "history")[0]["mode"] == "Garage"
    with pytest.raises(ServiceValidationError): await call(hass, "disarm", domain=D, mode=["armed_night"], code="1111")
    await go(hass, freezer, 21); assert st(hass) == "triggered" and at(hass, "armed_modes") == ["armed_home", "armed_night", "armed_custom_bypass"]
    await go(hass, freezer, 40); assert st(hass) == "armed_night"
    assert [c.data["m"] for c in calls] == ["triggered|Garage", "ended|Garage"]
    # Un seul mode désarmé.
    hass.states.async_set("binary_sensor.garage", "off"); await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError): await call(hass, "disarm", domain=D, mode=["armed_custom_bypass"], code="9")
    await call(hass, "disarm", domain=D, mode=["armed_custom_bypass"], code="1111")
    assert ev[-1].data["evenement"] == "disarmed" and ev[-1].data["mode_nom"] == "Garage"
    on(hass, "garage"); await hass.async_block_till_done(); assert st(hass) == "armed_night"
    on(hass, "window", "window"); await hass.async_block_till_done(); assert st(hass) == "triggered" and len(calls) == 2
    await call(hass, "alarm_disarm", code="1111"); assert st(hass) == "disarmed" and at(hass, "armed_modes") == []
    off(hass); await hass.async_block_till_done()
    # Les commandes standard remplacent ; retirer le dernier mode désarme.
    await call(hass, "alarm_arm_night", code="1111"); hass.states.async_set("binary_sensor.garage", "off")
    await call(hass, "alarm_arm_custom_bypass", code="1111"); assert at(hass, "armed_modes") == ["armed_custom_bypass"]
    await call(hass, "disarm", domain=D, mode="armed_custom_bypass", code="1111"); assert st(hass) == "disarmed"

async def test_modes_strictest_and_refusal(hass, freezer):
    hass.states.async_set("binary_sensor.garage", "off", {"device_class": "door"})
    g = zone("armed_custom_bypass", "Garage", "garage", immediate_sensors=[], delayed_sensors=["binary_sensor.door", "binary_sensor.garage"], exit_delay=10, entry_delay=5)
    entry = await setup(hass, [away(exit_delay=30, entry_delay=20), g, zone("armed_night", "Nuit", "door")], code_to_arm=False)
    await call(hass, "arm", domain=D, mode=["armed_away", "armed_custom_bypass"]); assert st(hass) == "arming"
    on(hass, "garage"); await go(hass, freezer, 11); assert st(hass) == "arming"  # le délai le plus long
    await go(hass, freezer, 20)
    assert at(hass, "armed_modes") == ["armed_away"] and at(hass, "refused_by") == ["binary_sensor.garage"]
    hass.states.async_set("binary_sensor.garage", "off"); await call(hass, "arm", domain=D, mode="armed_custom_bypass", add=True)
    # Rechargement pendant l'ajout.
    assert await hass.config_entries.async_reload(entry.entry_id); await hass.async_block_till_done()
    assert at(hass, "arming_modes") == ["armed_custom_bypass"]; await go(hass, freezer, 11)
    assert at(hass, "armed_modes") == ["armed_away", "armed_custom_bypass"] and at(hass, "refused_by") == []
    on(hass, "door"); await hass.async_block_till_done(); assert st(hass) == "pending"
    await go(hass, freezer, 6); assert st(hass) == "triggered"  # délai d'entrée le plus court
    await call(hass, "alarm_disarm"); off(hass); await hass.async_block_till_done()
    await call(hass, "arm", domain=D, mode=["armed_away", "armed_night"]); await go(hass, freezer, 31)
    on(hass, "door"); await hass.async_block_till_done(); assert st(hass) == "triggered"  # immédiat l'emporte

async def test_add_needs_only_arm_right(hass):
    await setup(hass, [away(exit_delay=0), zone("armed_night", "Nuit", "motion"), code("B", "2222", disarm=False)])
    await call(hass, "arm", domain=D, mode="armed_away", code="2222")
    await call(hass, "arm", domain=D, mode="armed_night", code="2222", add=True); assert len(at(hass, "armed_modes")) == 2
    for s, d in (("arm", {"mode": "armed_night"}), ("disarm", {"mode": "armed_night"})):
        with pytest.raises(ServiceValidationError): await call(hass, s, domain=D, code="2222", **d)
    assert len(at(hass, "armed_modes")) == 2

@pytest.mark.parametrize(("phase", "after"), [("armed", "armed_away"), ("arming", "arming"), ("triggered", "triggered"), ("disarmed", "disarmed")])
async def test_upgrade_from_12(hass, hass_storage, phase, after):
    until = (dt_util.utcnow() + timedelta(seconds=50)).isoformat()
    hass_storage["alarme_maison.state"] = {"version": 1, "key": "alarme_maison.state", "data": {"phase": phase, "mode": None if phase == "disarmed" else "armed_away", "since": until,
        "deadline": until if phase in ("arming", "triggered") else None, "force": False, "changed_by": "A", "triggered_by": [], "refused_by": [], "bypassed": [], "history": []}}
    await setup(hass, [away()]); assert st(hass) == after

async def test_zones(hass):
    hass.states.async_set("binary_sensor.garage", "off", {"device_class": "door"})
    entry = await setup(hass, [away(exit_delay=0), zone("armed_custom_bypass", "Cave", "motion")], code_to_arm=False)
    f = hass.config_entries.subentries
    async def add(kind="mode", **data):
        r = await f.async_init((entry.entry_id, kind), context={"source": "user"})
        r = await f.async_configure(r["flow_id"], data); await hass.async_block_till_done(); return r
    z = {"mode": "zone", "delayed_sensors": [], "exit_delay": 0, "entry_delay": 0, "ignore_open": False}
    assert (await add(**z, immediate_sensors=["binary_sensor.garage"]))["errors"] == {"name": "name_required"}
    assert (await add(**z, name="cave", immediate_sensors=["binary_sensor.garage"]))["errors"] == {"name": "name_exists"}
    r = await add(**z, name="Garage", icon="mdi:garage", immediate_sensors=["binary_sensor.garage"]); assert r["data"]["mode"] == "zone_garage"
    assert (await add(**z, name="Abri de jardin", immediate_sensors=["binary_sensor.door"]))["data"]["mode"] == "zone_abri_de_jardin"
    assert [m["key"] for m in at(hass, "modes")] == ["armed_away", "armed_custom_bypass", "zone_garage", "zone_abri_de_jardin"]
    assert at(hass, "modes")[2]["icon"] == "mdi:garage"
    # Renommée : même clé ; son ancien nom redevient libre sans collision.
    s = next(s for s in entry.subentries.values() if s.title == "Garage")
    r = await f.async_init((entry.entry_id, "mode"), context={"source": "reconfigure", "subentry_id": s.subentry_id})
    r = await f.async_configure(r["flow_id"], {**{k: v for k, v in z.items() if k != "mode"}, "name": "Box", "immediate_sensors": ["binary_sensor.garage"]})
    assert r["reason"] == "reconfigure_successful"; await hass.async_block_till_done()
    assert (await add(**z, name="Garage", immediate_sensors=["binary_sensor.smoke"]))["data"]["mode"] == "zone_garage_2"
    calls = async_mock_service(hass, "test", "go")
    assert (await add("action", name="A", events=["triggered"], modes=["zone_garage"], actions=[{"action": "test.go", "data": {"m": "{{ mode_nom }}"}}]))["type"] == "create_entry"
    await call(hass, "arm", domain=D, mode=["zone_garage", "zone_abri_de_jardin"])
    assert st(hass) == "armed_custom_bypass" and at(hass, "armed_modes") == ["zone_garage", "zone_abri_de_jardin"]
    await call(hass, "arm", domain=D, mode="armed_away", add=True); assert st(hass) == "armed_away"
    await call(hass, "disarm", domain=D, mode="armed_away"); assert st(hass) == "armed_custom_bypass"
    with pytest.raises(ServiceValidationError): await call(hass, "arm", domain=D, mode="zone_rien")
    on(hass, "garage"); await hass.async_block_till_done()
    assert st(hass) == "triggered" and [c.data["m"] for c in calls] == ["Box"]
    await call(hass, "alarm_disarm"); assert st(hass) == "disarmed"

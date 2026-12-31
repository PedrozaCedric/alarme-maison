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
    c = {"user_id": "none", "name": "Voisin", "code": "4321", "can_arm": True, "can_disarm": True}
    assert (await add("code", {**c, "code": "12"}))["errors"] == {"code": "code_format"}
    assert (await add("code", c))["type"] == "create_entry"
    assert (await add("code", c))["errors"] == {"code": "code_used"}
    assert "4321" not in str(entry.as_dict())
    assert (await add("action", {"name": "x", "events": ["triggered"], "modes": [], "actions": [{"zz": 1}]}))["errors"] == {"actions": "invalid_action"}
    assert (await add("action", {"name": "x", "events": ["triggered"], "modes": [], "actions": [{"action": "siren.turn_on"}]}))["type"] == "create_entry"
    s = next(s for s in entry.subentries.values() if s.subentry_type == "code")
    r = await f.async_init((entry.entry_id, "code"), context={"source": "reconfigure", "subentry_id": s.subentry_id})
    r = await f.async_configure(r["flow_id"], {"user_id": "none", "name": "Voisine", "can_arm": True, "can_disarm": True})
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

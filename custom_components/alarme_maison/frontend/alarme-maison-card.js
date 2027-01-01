/* Carte Alarme Maison : armer et désarmer par code. */
const ICONS = {
  armed_away: "mdi:shield-lock",
  armed_home: "mdi:shield-home",
  armed_night: "mdi:shield-moon",
  armed_vacation: "mdi:shield-airplane",
  armed_custom_bypass: "mdi:shield-star",
};
const ERRORS = {
  unknown_mode: "Ce mode n'est pas configuré",
  disarm_first: "Désarme d'abord l'alarme",
  code_required: "Code obligatoire",
  code_arm_required: "Code obligatoire",
  wrong_code: "Code faux",
  locked: "Trop d'essais. Réessaie dans {seconds} s",
  not_allowed: "{name} n'a pas ce droit",
  sensors_open: "Pas fermé : {sensors}",
  test_disarm_first: "Désarme l'alarme avant de tester",
};
const IDLE_MS = 30000;

const esc = (value) =>
  String(value == null ? "" : value).replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
  );

const STYLE = `
  :host { display: block; height: 100%; }
  ha-card {
    height: 100%; box-sizing: border-box; padding: 16px; outline: none;
    display: flex; flex-direction: column; gap: 16px;
    --c: var(--state-inactive-color, #7a7a7a);
  }
  ha-card.armed { --c: var(--success-color, #43a047); }
  ha-card.arming, ha-card.pending { --c: var(--warning-color, #ffa600); }
  ha-card.triggered { --c: var(--error-color, #db4437); border-color: var(--c); }
  .head { display: flex; align-items: center; gap: 12px; min-height: 48px; }
  .badge {
    position: relative; width: 48px; height: 48px; flex: none; color: var(--c);
    display: flex; align-items: center; justify-content: center;
  }
  .badge::before {
    content: ""; position: absolute; top: 0; left: 0; right: 0; bottom: 0;
    border-radius: 50%; background: var(--c); opacity: .18;
  }
  .badge ha-icon { position: relative; --mdc-icon-size: 26px; }
  .texts { min-width: 0; flex: 1; }
  .title { font-size: 18px; font-weight: 500; line-height: 24px; color: var(--primary-text-color); }
  .sub { font-size: 14px; line-height: 20px; color: var(--secondary-text-color); overflow-wrap: anywhere; }
  .count { font-size: 28px; font-weight: 500; color: var(--primary-text-color); font-variant-numeric: tabular-nums; }
  .bar { height: 4px; border-radius: 2px; background: var(--divider-color); overflow: hidden; }
  .bar i { display: block; height: 100%; width: 100%; background: var(--c); transform-origin: left; }
  .modes { display: grid; grid-template-columns: repeat(auto-fit, minmax(96px, 1fr)); gap: 8px; }
  button {
    font: inherit; color: var(--primary-text-color); cursor: pointer; border: 0; margin: 0;
    background: var(--secondary-background-color); border-radius: 12px; min-height: 56px;
    -webkit-tap-highlight-color: transparent; touch-action: manipulation;
  }
  button:active { filter: brightness(.9); }
  button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  button:disabled { opacity: .5; cursor: default; }
  .mode { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 12px 8px; }
  .mode ha-icon { --mdc-icon-size: 28px; color: var(--primary-color); }
  .mode.on { box-shadow: inset 0 0 0 2px var(--success-color, #43a047); }
  .mode.on ha-icon { color: var(--success-color, #43a047); }
  .mode.picked { box-shadow: inset 0 0 0 2px var(--primary-color); }
  .mode small { font-size: 12px; line-height: 16px; color: var(--secondary-text-color); }
  .pad { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; width: 100%; max-width: 320px; margin: 0 auto; }
  .pad button { font-size: 22px; }
  .primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .line { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .line span { font-size: 16px; }
  .link { background: none; min-height: 44px; padding: 0 12px; color: var(--primary-color); }
  .dots { height: 24px; text-align: center; font-size: 24px; line-height: 24px; letter-spacing: 6px; color: var(--primary-text-color); }
  .dots.empty { font-size: 14px; letter-spacing: 0; color: var(--secondary-text-color); }
  .msg { display: flex; align-items: center; gap: 8px; font-size: 14px; line-height: 20px; color: var(--primary-text-color); }
  .msg ha-icon { flex: none; color: var(--warning-color, #ffa600); }
  .msg.error ha-icon { color: var(--error-color, #db4437); }
  .msg div { overflow-wrap: anywhere; }
  ul { list-style: none; margin: 0; padding: 0; max-height: 50vh; overflow-y: auto; }
  li { display: flex; align-items: center; gap: 12px; min-height: 44px; font-size: 16px; line-height: 20px; color: var(--primary-text-color); }
  li ha-icon { flex: none; color: var(--secondary-text-color); }
  li span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  li small { flex: none; font-size: 14px; color: var(--secondary-text-color); }
  li.ok ha-icon { color: var(--success-color, #43a047); }
  li.bad ha-icon { color: var(--error-color, #db4437); }
  .history { border-top: 1px solid var(--divider-color); padding-top: 8px; }
  .history .line { min-height: 44px; }
  .history .line span { font-size: 14px; color: var(--secondary-text-color); }
  .event { padding: 4px 0 8px; line-height: 20px; overflow-wrap: anywhere; }
  .event b { display: block; font-size: 16px; font-weight: 500; color: var(--primary-text-color); }
  .event span { font-size: 14px; color: var(--secondary-text-color); }
  .wide { width: 100%; padding: 0 12px; }
  @media (prefers-reduced-motion: no-preference) {
    ha-card.triggered .badge::before { animation: pulse 1s ease-in-out infinite alternate; }
    @keyframes pulse { to { opacity: .5; } }
  }
`;

class AlarmeMaisonCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._digits = "";
    this._target = null; // « test » ou « off:mode », en attente du code
    this._picked = []; // modes à armer, en attente du code
    this._error = "";
    this._blocked = null; // { modes, code, text } : armement refusé, proposé « quand même »
    this._busy = false;
    this._key = "";
  }

  static getStubConfig(hass) {
    const id = Object.keys(hass.states).find(
      (e) =>
        e.startsWith("alarm_control_panel.") &&
        hass.states[e].attributes.integration === "alarme_maison"
    );
    return { entity: id || "" };
  }

  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: {
            entity: { filter: { domain: "alarm_control_panel", integration: "alarme_maison" } },
          },
        },
        { name: "name", selector: { text: {} } },
      ],
      computeLabel: (s) => (s.name === "entity" ? "Alarme" : "Titre (facultatif)"),
    };
  }

  setConfig(config) {
    if (!config || typeof config.entity !== "string") throw new Error("Choisis une alarme");
    this._config = config;
    this._key = "";
    this._render();
  }

  getCardSize() {
    return 5;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  connectedCallback() {
    this._timer = setInterval(() => this._tick(), 250);
    this._render();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    this._reset();
  }

  get _state() {
    return this._hass && this._config && this._hass.states[this._config.entity];
  }

  _reset() {
    clearTimeout(this._idle);
    this._digits = "";
    this._target = null;
    this._picked = [];
    this._error = "";
    this._blocked = null;
  }

  // Le clavier et le code tapé disparaissent après 30 s sans appui.
  _touch() {
    clearTimeout(this._idle);
    this._idle = setTimeout(() => {
      this._reset();
      this._render(true);
    }, IDLE_MS);
  }

  _name(id) {
    const s = this._hass.states[id];
    return (s && s.attributes.friendly_name) || id;
  }

  _names(ids) {
    return (ids || []).map((id) => this._name(id)).join(", ");
  }

  _render(force) {
    const state = this._state;
    if (!this._config || !this._hass) return;
    const attrs = state ? state.attributes : {};
    const phase = state ? state.state : "missing";
    if (phase !== this._phase) {
      // Changement d'état : une saisie en cours n'a plus de sens.
      if (this._phase !== undefined) this._reset();
      this._phase = phase;
    }
    const key = JSON.stringify([
      phase, attrs.modes, attrs.triggered_by, attrs.refused_by, attrs.bypassed, attrs.changed_by,
      attrs.code_format, attrs.code_arm_required, attrs.deadline, attrs.history, this._all, attrs.test, attrs.silent,
      attrs.armed_modes, attrs.arming_modes, this._picked,
      this._target, this._error, this._blocked && this._blocked.text, this._busy,
    ]);
    if (!force && key === this._key) return;
    this._key = key;

    const focus = this.shadowRoot.activeElement;
    const focusKey = focus && focus.dataset ? focus.dataset.k : null;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>${this._html(state, phase, attrs)}`;
    const card = this.shadowRoot.querySelector("ha-card");
    card.addEventListener("click", (ev) => this._click(ev));
    card.addEventListener("keydown", (ev) => this._keydown(ev));
    if (focusKey) {
      const again = this.shadowRoot.querySelector(`[data-k="${focusKey}"]`);
      (again || card).focus({ preventScroll: true });
    }
    this._dots();
    this._tick();
  }

  _html(state, phase, attrs) {
    if (!state || phase === "unavailable" || phase === "unknown") {
      return `<ha-card tabindex="-1"><div class="head"><div class="badge"><ha-icon icon="mdi:shield-off"></ha-icon></div>
        <div class="texts"><div class="title">Alarme indisponible</div>
        <div class="sub">${esc(this._config.entity || "Aucune alarme choisie")}</div></div></div></ha-card>`;
    }
    const modes = attrs.modes || [];
    const label = (keys) => modes.filter((m) => (keys || []).includes(m.key)).map((m) => m.name).join(" + ");
    const adding = label(attrs.arming_modes);
    const armed = modes.filter((m) => (attrs.armed_modes || []).includes(m.key));
    const armedIcon = (armed.length === 1 && armed[0].icon) || ICONS[phase] || "mdi:shield";
    const test = phase === "disarmed" ? attrs.test : null;
    const by = attrs.changed_by ? `par ${attrs.changed_by}` : "";
    const cls = phase.startsWith("armed_") ? "armed" : phase;
    const view = {
      disarmed: ["mdi:shield-off-outline", "Désarmée", by],
      arming: ["mdi:shield-outline", `Armement · ${adding}`, "Quitte la maison"],
      armed: [armedIcon, `Armée · ${label(attrs.armed_modes)}`, adding ? `Armement de ${adding}…` : by],
      pending: ["mdi:shield-alert-outline", "Tape ton code", this._names(attrs.triggered_by)],
      triggered: [
        "mdi:bell-ring", "Alarme !",
        this._cause((attrs.triggered_by || []).map((id) => this._name(id))),
      ],
    }[cls] || ["mdi:shield", phase, ""];
    if (test) {
      view.splice(0, 3, "mdi:clipboard-check-outline", "Test des capteurs",
        `${test.seen.length} sur ${test.sensors.length} · fin à ${this._date(test.until).slice(-5)}`);
    }

    const parts = [];
    const countdown = attrs.deadline && (cls === "pending" || (attrs.arming_modes || []).length > 0) && cls !== "triggered";
    parts.push(`<div class="head">
      <div class="badge"><ha-icon icon="${esc(view[0])}"></ha-icon></div>
      <div class="texts">
        ${this._config.name ? `<div class="sub">${esc(this._config.name)}</div>` : ""}
        <div class="title">${esc(view[1])}</div>
        ${view[2] ? `<div class="sub">${esc(view[2])}</div>` : ""}
      </div>
      ${countdown ? '<div class="count"></div>' : ""}
    </div>`);
    if (countdown) parts.push('<div class="bar"><i></i></div>');

    if (cls === "armed" && (attrs.bypassed || []).length) {
      parts.push(this._msg(`Ignoré tant que ce n'est pas au repos : ${this._names(attrs.bypassed)}`));
    }
    if (cls !== "disarmed" && (attrs.silent || []).length) {
      parts.push(this._msg(`Ne répond plus : ${this._names(attrs.silent)}`, true));
    }
    if (test) parts.push(this._test(test));
    else if (cls === "pending" || cls === "triggered") {
      parts.push(this._confirm(attrs.code_format ? "Code pour désarmer" : "Désarmer", attrs.code_format, false));
    } else parts.push(this._body(attrs, modes, cls));
    if (cls !== "triggered" && cls !== "pending" && !this._target && !this._picked.length && !test) parts.push(this._history(attrs.history || []));
    return `<ha-card tabindex="-1" class="${cls}">${parts.join("")}</ha-card>`;
  }

  // Ce qui reste à essayer d'abord : la liste se vide en faisant le tour.
  _test(test) {
    const seen = new Set(test.seen);
    const rows = [...test.sensors].sort((a, b) => seen.has(a) - seen.has(b)).map((id) => {
      const s = this._hass.states[id];
      const mute = !s || s.state === "unavailable" || s.state === "unknown";
      const [icon, cls, label] = seen.has(id)
        ? ["mdi:check-circle", "ok", "Vu"]
        : mute
          ? ["mdi:alert-circle", "bad", "Ne répond pas"]
          : ["mdi:circle-outline", "", "À essayer"];
      return `<li class="${cls}"><ha-icon icon="${icon}"></ha-icon><span>${esc(this._name(id))}</span><small>${label}</small></li>`;
    });
    return `<div class="sub">Ouvre chaque porte et fenêtre, passe devant chaque détecteur. Pendant le test, rien ne sonne, même la fumée.</div>
      ${this._errorHtml()}<ul>${rows.join("")}</ul>
      <button class="primary wide" data-k="test-stop" ${this._busy ? "disabled" : ""}>Terminer le test</button>`;
  }

  _body(attrs, modes, cls) {
    if (!modes.length && cls === "disarmed") {
      return this._msg("Aucun mode : ajoute-en un sur la page de l'intégration Alarme Maison.");
    }
    if (this._blocked) {
      return `${this._msg(this._blocked.text)}
        <button class="primary wide" data-k="force" ${this._busy ? "disabled" : ""}>Armer quand même</button>
        <button class="link" data-k="cancel">Annuler</button>`;
    }
    if (this._target === "test") return this._pad("Tester les capteurs", true);

    const on = [...(attrs.armed_modes || []), ...(attrs.arming_modes || [])];
    const parts = [];
    if ((attrs.refused_by || []).length && !this._picked.length) {
      parts.push(this._msg(`Armement refusé, pas fermé : ${this._names(attrs.refused_by)}`));
    }
    if (cls === "disarmed" || modes.length > 1) parts.push(this._tiles(attrs, modes));

    if (this._picked.length) {
      const picked = modes.filter((m) => this._picked.includes(m.key));
      const open = [...new Set(picked.flatMap((m) => m.open || []))];
      if (open.length) parts.push(this._msg(`Ouvert : ${this._names(open)}`));
      const names = picked.map((m) => m.name).join(" + ");
      parts.push(this._confirm(`${on.length ? "Armer aussi" : "Armer"} · ${names}`, attrs.code_format && attrs.code_arm_required, true));
      if (modes.length > on.length + picked.length) {
        parts.push('<div class="sub">Touche un autre mode pour l\'ajouter.</div>');
      }
    } else if (this._target) {
      const mode = modes.find((m) => `off:${m.key}` === this._target) || { name: "" };
      parts.push(this._confirm(`Désarmer seulement · ${mode.name}`, attrs.code_format, true));
    } else if (cls === "disarmed") {
      const missing = [...new Set(modes.flatMap((m) => m.unavailable || []))];
      parts.push(this._errorHtml());
      if (missing.length) parts.push(this._msg(`Ne répond pas : ${this._names(missing)}`));
      parts.push(`<button class="link" data-k="test" ${this._busy ? "disabled" : ""}>Tester les capteurs</button>`);
    } else {
      parts.push(this._confirm(on.length > 1 ? "Tout désarmer" : attrs.code_format ? "Code pour désarmer" : "Désarmer", attrs.code_format, false));
    }
    return parts.join("");
  }

  _tiles(attrs, modes) {
    const armed = attrs.armed_modes || [];
    const arming = attrs.arming_modes || [];
    return `<div class="modes">${modes
      .map((m) => {
        const n = (m.open || []).length;
        const active = armed.includes(m.key) || arming.includes(m.key);
        const picked = this._picked.includes(m.key) || this._target === `off:${m.key}`;
        const text = armed.includes(m.key) ? "Armé" : arming.includes(m.key) ? "Armement…" : n ? `${n} ouvert${n > 1 ? "s" : ""}` : "Prêt";
        return `<button class="mode ${active ? "on" : ""} ${picked ? "picked" : ""}" aria-pressed="${active || picked}"
          data-k="mode:${esc(m.key)}" ${this._busy ? "disabled" : ""}>
          <ha-icon icon="${esc(m.icon || ICONS[m.key] || "mdi:shield-half-full")}"></ha-icon><span>${esc(m.name)}</span>
          <small>${text}</small></button>`;
      })
      .join("")}</div>`;
  }

  // Clavier si un code est demandé, sinon un simple bouton.
  _confirm(title, code, cancel) {
    if (code) return this._pad(title, cancel);
    return `${this._errorHtml()}<button class="primary wide" data-k="go" ${this._busy ? "disabled" : ""}>${esc(title)}</button>${
      cancel ? '<button class="link" data-k="cancel">Annuler</button>' : ""
    }`;
  }

  // Le premier capteur est celui qui a fait partir l'alarme.
  _cause(names) {
    if (!names.length) return "Déclenchée à la main";
    return names.length > 1 ? `${names[0]}, puis ${names.slice(1).join(", ")}` : names[0];
  }

  _date(iso) {
    const d = new Date(iso);
    const two = (n) => String(n).padStart(2, "0");
    return `${two(d.getDate())}.${two(d.getMonth() + 1)} à ${two(d.getHours())}:${two(d.getMinutes())}`;
  }

  _history(history) {
    if (!history.length) return "";
    const item = (h) => {
      const end = !h.end ? "" : h.by ? `, désarmée par ${h.by}` : h.by === null ? ", arrêtée toute seule" : ", désarmée";
      return `<div class="event"><b>${esc(this._cause(h.sensors))}</b>
        <span>${esc(`${this._date(h.start)}${h.mode ? ` · ${h.mode}` : ""}${end}`)}</span></div>`;
    };
    const shown = this._all ? history : history.slice(0, 1);
    return `<div class="history"><div class="line"><span>Dernière${this._all && history.length > 1 ? "s alarmes" : " alarme"}</span>${
      history.length > 1
        ? `<button class="link" data-k="history" aria-expanded="${!!this._all}">${this._all ? "Réduire" : "Tout voir"}</button>`
        : ""
    }</div>${shown.map(item).join("")}</div>`;
  }

  _msg(text, error) {
    return `<div class="msg ${error ? "error" : ""}" ${error ? 'role="alert"' : ""}>
      <ha-icon icon="mdi:alert-circle"></ha-icon><div>${esc(text)}</div></div>`;
  }

  _errorHtml() {
    return this._error ? this._msg(this._error, true) : "";
  }

  _pad(title, cancel) {
    const off = this._busy ? "disabled" : "";
    const digit = (n) => `<button data-k="${n}" ${off}>${n}</button>`;
    return `<div class="line"><span>${esc(title)}</span>${
      cancel ? '<button class="link" data-k="cancel">Annuler</button>' : ""
    }</div>${this._errorHtml()}<div class="dots" aria-live="off"></div>
      <div class="pad">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(digit).join("")}
      <button data-k="back" aria-label="Effacer" ${off}><ha-icon icon="mdi:backspace-outline"></ha-icon></button>
      ${digit(0)}
      <button data-k="ok" class="primary" aria-label="Valider" ${off}><ha-icon icon="mdi:check"></ha-icon></button></div>`;
  }

  _dots() {
    const el = this.shadowRoot.querySelector(".dots");
    if (!el) return;
    el.classList.toggle("empty", !this._digits);
    el.textContent = this._digits ? "•".repeat(this._digits.length) : "Tape le code";
  }

  _tick() {
    const count = this.shadowRoot.querySelector(".count");
    const state = this._state;
    if (!count || !state || !state.attributes.deadline) return;
    const end = Date.parse(state.attributes.deadline);
    const total = end - Date.parse(state.attributes.since);
    const left = Math.max(0, end - Date.now());
    count.textContent = Math.ceil(Math.min(left, total) / 1000);
    const bar = this.shadowRoot.querySelector(".bar i");
    if (bar && total > 0) bar.style.transform = `scaleX(${Math.min(1, left / total)})`;
  }

  _click(ev) {
    const button = ev.target.closest("button[data-k]");
    if (button && !button.disabled) this._press(button.dataset.k);
  }

  _keydown(ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey || this._busy) return;
    if (!this.shadowRoot.querySelector(".pad")) return;
    if (/^[0-9]$/.test(ev.key)) this._press(ev.key);
    else if (ev.key === "Backspace") this._press("back");
    else if (ev.key === "Escape") this._press("cancel");
    else if (ev.key === "Enter") {
      // Sur un bouton, Entrée le presse déjà ; valide seulement s'il s'agit d'un chiffre.
      const k = this.shadowRoot.activeElement && this.shadowRoot.activeElement.dataset.k;
      if (k && !/^[0-9]$/.test(k)) return;
      this._press("ok");
    } else return;
    ev.preventDefault();
    ev.stopPropagation();
  }

  _press(k) {
    this._touch();
    if (/^[0-9]$/.test(k)) {
      if (this._digits.length < 10) this._digits += k;
      if (this._error) {
        this._error = "";
        this._render();
      }
      this._dots();
    } else if (k === "back") {
      this._digits = this._digits.slice(0, -1);
      this._dots();
    } else if (k === "cancel") {
      this._reset();
      this._render();
    } else if (k === "ok") {
      if (!this._digits) return;
      const code = this._digits;
      this._digits = "";
      this._submit(code);
    } else if (k === "go") {
      this._submit();
    } else if (k === "test") {
      this._error = "";
      if (this._state.attributes.code_format) {
        this._target = "test";
        this._render();
        this.shadowRoot.querySelector("ha-card").focus({ preventScroll: true });
      } else this._setTest(true);
    } else if (k === "test-stop") {
      this._setTest(false);
    } else if (k === "history") {
      this._all = !this._all;
      this._render();
    } else if (k === "force") {
      const { modes, code } = this._blocked;
      this._arm(modes, code, true);
    } else if (k.startsWith("mode:")) {
      this._pick(k.slice(5));
    }
  }

  _pick(key) {
    const attrs = this._state.attributes;
    const on = [...(attrs.armed_modes || []), ...(attrs.arming_modes || [])];
    this._error = "";
    this._digits = "";
    if (on.includes(key)) {
      // Un seul mode armé : le désarmer revient à tout désarmer, déjà proposé.
      const target = `off:${key}`;
      this._target = on.length > 1 && this._target !== target ? target : null;
      this._picked = [];
    } else {
      this._target = null;
      this._picked = this._picked.includes(key)
        ? this._picked.filter((k) => k !== key)
        : [...this._picked, key];
      // Ni code ni choix à faire : on arme tout de suite.
      if (this._picked.length && (attrs.modes || []).length === 1 && !(attrs.code_format && attrs.code_arm_required)) {
        this._arm(this._picked);
        return;
      }
    }
    this._render();
    const card = this.shadowRoot.querySelector("ha-card");
    if (!this.shadowRoot.activeElement) card.focus({ preventScroll: true });
  }

  _submit(code) {
    if (this._target === "test") return this._setTest(true, code);
    if (this._target) return this._disarm(code, this._target.slice(4));
    if (this._picked.length) return this._arm(this._picked, code);
    return this._disarm(code);
  }

  _arm(modes, code, force) {
    const data = { mode: modes, add: this._state.state !== "disarmed" };
    if (code) data.code = code;
    if (force) data.force = true;
    return this._call("alarme_maison", "arm", data, (err) => {
      if (err.translation_key !== "sensors_open") return false;
      this._blocked = { modes, code, text: this._text(err) };
      this._picked = [];
      return true;
    });
  }

  _setTest(active, code) {
    return this._call("alarme_maison", "test", code ? { active, code } : { active });
  }

  _disarm(code, mode) {
    const data = code ? { code } : {};
    if (mode) return this._call("alarme_maison", "disarm", { ...data, mode: [mode] });
    return this._call("alarm_control_panel", "alarm_disarm", data);
  }

  async _call(domain, service, data, onError) {
    this._busy = true;
    this._error = "";
    this._render();
    try {
      await this._hass.callService(domain, service, data, { entity_id: this._config.entity }, false);
      this._reset();
    } catch (err) {
      if (!onError || !onError(err)) {
        this._blocked = null;
        this._error = this._text(err);
      }
      this._touch();
    } finally {
      this._busy = false;
      this._render();
    }
  }

  _text(err) {
    const text = ERRORS[err && err.translation_key];
    if (!text) return (err && err.message) || "Erreur inconnue";
    const values = err.translation_placeholders || {};
    return text.replace(/\{(\w+)\}/g, (_, name) => values[name] || "");
  }
}

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "alarme-maison-card")) {
  window.customCards.push({
    type: "alarme-maison-card",
    name: "Alarme Maison",
    description: "Armer et désarmer l'alarme par code.",
    preview: true,
  });
}

// Home Assistant remplace le registre des éléments pendant son démarrage : une carte
// enregistrée avant serait oubliée (« Erreur de configuration »). On attend donc qu'il
// soit prêt, avec une limite pour les pages qui n'ont pas cet élément.
Promise.race([
  customElements.whenDefined("home-assistant"),
  new Promise((resolve) => setTimeout(resolve, 10000)),
]).then(() => {
  if (!customElements.get("alarme-maison-card")) {
    customElements.define("alarme-maison-card", AlarmeMaisonCard);
  }
});

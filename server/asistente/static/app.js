// Panel de control del asistente. Sin dependencias ni compilación.
import { $, h, api, icon } from "./common.js";
import { startPhone, playChime } from "./phone.js";
import { initShortcuts } from "./shortcuts.js";
import { initLauncher } from "./launcher.js";
import { initApps } from "./apps.js";
import { initLlm } from "./llm.js";

// --- Pestañas --------------------------------------------------------------------------------

const views = {
  panel: { el: $("#view-panel") },
  shortcuts: { el: $("#view-shortcuts"), init: () => initShortcuts($("#view-shortcuts")) },
  layout: { el: $("#view-layout"), init: () => initLauncher($("#view-layout")) },
  apps: { el: $("#view-apps"), init: () => initApps($("#view-apps")) },
  ia: { el: $("#view-ia"), init: () => initLlm($("#view-ia")) },
};

async function showView(name) {
  for (const [key, view] of Object.entries(views)) {
    view.el.hidden = key !== name;
    if (key !== name) view.api?.hide?.();
  }
  document.querySelectorAll("#tabs .tab").forEach((tab) => tab.classList.toggle("on", tab.dataset.view === name));
  const view = views[name];
  if (view.init) view.api ??= view.init();
  await view.api?.show();
}

document.querySelectorAll("#tabs .tab").forEach((tab) => tab.addEventListener("click", () => showView(tab.dataset.view)));

// Icono de cada pestaña (Lucide).
const TAB_ICONS = { panel: "house", shortcuts: "zap", layout: "layout-grid", apps: "puzzle", ia: "sparkles" };
document.querySelectorAll("#tabs .tab").forEach((tab) => {
  const svg = icon(TAB_ICONS[tab.dataset.view]);
  if (svg) tab.prepend(svg);
});

// --- Tema (automático → claro → oscuro) y giro del móvil simulado ------------------------------

const THEME = { auto: ["sun-moon", "automático"], light: ["sun", "claro"], dark: ["moon", "oscuro"] };
function paintThemeButton() {
  const [symbol, name] = THEME[window.asistenteTheme.get()];
  $("#theme-toggle").replaceChildren(icon(symbol, { size: "1.2em" }));
  $("#theme-toggle").title = `Tema ${name} (clic para cambiar)`;
}
$("#theme-toggle").addEventListener("click", () => {
  window.asistenteTheme.cycle();
  paintThemeButton();
});
paintThemeButton();

$("#rotate").addEventListener("click", () => $("#phone-frame").classList.toggle("landscape"));

function fmtDuration(seconds) {
  if (seconds < 60) return `${seconds} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min`;
  const hours = Math.floor(seconds / 3600);
  return `${hours} h ${Math.floor((seconds % 3600) / 60)} min`;
}

const fmtTime = (epochSeconds) => new Date(epochSeconds * 1000).toLocaleTimeString("es-ES");
const fmtDate = (epochSeconds) => new Date(epochSeconds * 1000).toLocaleString("es-ES");

// Vuelve a pintar una zona solo si sus datos cambiaron (evita parpadeos y pérdidas de foco).
const lastRendered = {};
function renderIfChanged(key, value, render) {
  const serialized = JSON.stringify(value);
  if (lastRendered[key] === serialized) return;
  lastRendered[key] = serialized;
  render(value);
}

// --- Estado del servidor -----------------------------------------------------------------

const HOOK_LABEL = {
  ok: ["ok", "instalado"],
  outdated: ["warn", "desactualizado (otra ruta): reinstala"],
  missing: ["bad", "no instalado"],
};

function renderStatus(s) {
  renderBridge(s.bridge);
  $("#srv-dot").className = "dot ok";
  $("#srv-text").textContent = "Servidor activo";
  $("#srv-meta").textContent = `v${s.version} · puerto ${s.port} · activo ${fmtDuration(s.uptime)}`;

  renderIfChanged("devices", s.clients.map((c) => [c.name, c.model, c.app_version, c.remote]), () => {
    $("#devices").replaceChildren(
      ...s.clients.map((c) =>
        h("li", {},
          h("span", { class: "dot ok" }),
          h("span", { class: "what" },
            c.name,
            h("small", { text: [c.model, c.app_version && `app ${c.app_version}`, c.remote].filter(Boolean).join(" · ") }),
          ),
        ),
      ),
    );
    $("#devices-empty").hidden = s.clients.length > 0;
  });

  renderIfChanged("claude", s.claude, renderClaude);
  renderIfChanged("hooks", s.hooks, (hooks) => {
    $("#hook-events").replaceChildren(
      ...Object.entries(hooks.events).map(([event, state]) => {
        const [dot, label] = HOOK_LABEL[state];
        return h("li", {}, h("span", { class: `dot ${dot}` }), h("span", { class: "what", text: `${event}: ${label}` }));
      }),
    );
    $("#hook-error").textContent = hooks.error || "";
    $("#hook-path").textContent = `Archivo: ${hooks.path}`;
    const states = Object.values(hooks.events);
    $("#hook-install").textContent = states.includes("outdated") ? "Reinstalar hooks" : "Instalar hooks";
    $("#hook-install").disabled = hooks.installed || Boolean(hooks.error);
    $("#hook-uninstall").disabled = states.every((state) => state === "missing") || Boolean(hooks.error);
  });

  renderIfChanged("apk", s.apk, (apk) => {
    $("#apk-download").hidden = !apk.available;
    $("#apk-info").textContent = apk.available
      ? `Disponible${apk.version_name ? ` · versión ${apk.version_name}` : ""} · ${apk.size_mb} MB · generado el ${fmtDate(apk.modified)}`
      : `No hay APK en este equipo. Cópialo como asistente.apk a: ${apk.drop_dir}`;
  });

  renderIfChanged("plugins", s.plugins, (plugins) => {
    $("#plugins").replaceChildren(
      ...plugins.map((p) =>
        h("li", {},
          h("label", { class: "switch-row" },
            h("input", {
              type: "checkbox",
              ...(p.enabled ? { checked: "" } : {}),
              onchange: (event) => action(() => api(`/plugins/${p.id}`, { enabled: event.target.checked })),
            }),
            p.title,
          ),
        ),
      ),
    );
  });

  $("#speak").checked = s.speak;
  const { clock, notices } = s.screen;
  $("#glow").checked = notices.glow;
  if (document.activeElement !== $("#chime")) $("#chime").value = notices.chime ?? "bell";
  $("#blur").checked = notices.blur;
  $("#idle-clock").checked = clock.enabled;
  $("#clock-24h").checked = clock.hour24;
  $("#clock-seconds").checked = clock.seconds;
  $("#idle-seconds").disabled = !clock.enabled;
  // Si el valor guardado no está entre las opciones, se añade para no mostrar otro distinto.
  const idleSelect = $("#idle-seconds");
  if (![...idleSelect.options].some((o) => Number(o.value) === clock.idle_seconds)) {
    idleSelect.append(h("option", { value: String(clock.idle_seconds), text: `${clock.idle_seconds} segundos sin tocarlo` }));
  }
  if (document.activeElement !== idleSelect) idleSelect.value = String(clock.idle_seconds);

  renderIfChanged("recent", s.recent, (recent) => {
    $("#recent").replaceChildren(
      ...recent.map((e) =>
        h("li", {},
          h("span", { class: `dot ${e.level}` }),
          h("span", { class: "what" }, e.title, h("small", { text: [e.body, e.note].filter(Boolean).join(" · ") })),
          h("span", { class: "when", text: fmtTime(e.ts) }),
        ),
      ),
    );
    $("#recent-empty").hidden = recent.length > 0;
  });
}

// --- Uso y límites de Claude ---------------------------------------------------------------------

const fmtTokens = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1).replace(".", ",")} M` : n >= 1e3 ? `${Math.round(n / 1e3)} k` : String(n));

function fmtRemaining(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const d = Math.floor(s / 86400), hh = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d} d ${hh} h` : hh ? `${hh} h ${String(m).padStart(2, "0")} min` : `${Math.max(m, 1)} min`;
}

function renderClaude(claude) {
  const now = Date.now() / 1000;
  const rows = [];
  for (const [key, label] of [["five_hour", "Ventana de 5 h"], ["seven_day", "Semana"]]) {
    const limit = claude.limits?.[key];
    const used = claude.usage?.[key];
    if (limit) rows.push([label, `${Math.round(limit.used)} % del límite · reinicia en ${fmtRemaining(limit.resets_at - now)}`]);
    if (used && (used.messages || used.tokens)) rows.push([`${label} (tokens)`, `${fmtTokens(used.tokens)} · ${used.messages} respuestas`]);
  }
  $("#claude-usage").replaceChildren(...rows.map(([what, value]) => h("li", {}, h("span", { class: "what" }, what, h("small", { text: value })))));
  $("#claude-usage-empty").hidden = rows.length > 0;
  const state = claude.statusline?.state;
  $("#statusline-note").textContent = claude.statusline?.error
    || { ok: "Límites del plan activados: se actualizan con cada respuesta de Claude Code (hace falta una sesión nueva).", other: "Ya tienes una línea de estado propia en Claude Code: no la sustituyo (los límites del plan no estarán disponibles).", outdated: "Activada con otra ruta: vuelve a activarla.", missing: "" }[state] || "";
  $("#statusline-install").textContent = state === "outdated" ? "Reactivar límites del plan" : "Activar límites del plan";
  $("#statusline-install").disabled = state === "ok" || state === "other" || Boolean(claude.statusline?.error);
  $("#statusline-uninstall").disabled = state !== "ok" && state !== "outdated";
}

async function refresh() {
  try {
    renderStatus(await api("/status"));
  } catch {
    $("#srv-dot").className = "dot bad";
    $("#srv-text").textContent = "El servidor no responde";
  }
}

async function action(fn) {
  try { await fn(); } catch (error) { alert(error.message); }
  refresh();
}

// --- Controles ---------------------------------------------------------------------------

$("#statusline-install").addEventListener("click", () => action(() => api("/claude/statusline", { action: "install" })));
$("#statusline-uninstall").addEventListener("click", () => action(() => api("/claude/statusline", { action: "uninstall" })));
$("#hook-install").addEventListener("click", () => action(() => api("/hooks", { action: "install" })));
$("#hook-uninstall").addEventListener("click", () => action(() => api("/hooks", { action: "uninstall" })));
$("#speak").addEventListener("change", (event) => action(() => api("/settings", { speak: event.target.checked })));
for (const [id, key] of [["#glow", "glow"], ["#blur", "blur"], ["#idle-clock", "idle_clock"], ["#clock-24h", "clock_24h"], ["#clock-seconds", "clock_seconds"]]) {
  $(id).addEventListener("change", (event) => action(() => api("/settings", { [key]: event.target.checked })));
}
$("#chime").addEventListener("change", (event) => {
  playChime(event.target.value); // se oye al elegirlo (en este PC; el móvil suena al llegar un aviso)
  action(() => api("/settings", { chime: event.target.value }));
});
$("#idle-seconds").addEventListener("change", (event) => action(() => api("/settings", { idle_seconds: Number(event.target.value) })));
document.querySelectorAll("[data-test]").forEach((button) =>
  button.addEventListener("click", () => action(() => api("/test", { kind: button.dataset.test }))),
);
$("#open-emulator").addEventListener("click", () =>
  window.open("/emulator", "asistente-emulador", "popup,width=430,height=880"),
);

// --- Puente por internet (Dash) ------------------------------------------------------------

const BRIDGE_TEXT = {
  off: "Desactivado.",
  connecting: "Conectando con el puente…",
  online: "Conectado al puente: el móvil puede entrar por internet.",
  error: "No se pudo conectar.",
};

function renderBridge(bridge) {
  if (!bridge) return;
  // Primera vez (sin clave): se pide la clave de la cuenta, que hace de token del PC.
  let skipped = false;
  try { skipped = localStorage.getItem("setup-skipped") === "1"; } catch { /* sin almacenamiento */ }
  if (!$("#setup").dataset.busy) $("#setup").hidden = bridge.has_key || skipped;
  const status = $("#bridge-status");
  const text = BRIDGE_TEXT[bridge.state] || "";
  status.textContent = [text, bridge.detail].filter(Boolean).join(" ") + (bridge.state === "online" && bridge.sessions ? ` Sesiones: ${bridge.sessions}.` : "");
  status.className = "small " + (bridge.state === "online" ? "ok" : bridge.state === "error" ? "bad" : "muted");
  const form = $("#bridge-form");
  if (!form.contains(document.activeElement)) {
    $("#bridge-url").value = bridge.url || "https://dash.pirueta.online";
    $("#bridge-enabled").checked = bridge.enabled;
    $("#bridge-key").placeholder = bridge.has_key ? "Clave guardada (escribe otra para cambiarla)" : "Pega aquí tu clave";
  }
  $("#bridge-clear").disabled = !bridge.has_key;
}

$("#bridge-form").addEventListener("submit", (event) => {
  event.preventDefault();
  action(async () => {
    const key = $("#bridge-key").value.trim();
    await api("/bridge", { enabled: $("#bridge-enabled").checked, url: $("#bridge-url").value.trim(), ...(key ? { key } : {}) }, "PUT");
    $("#bridge-key").value = "";
  });
});
$("#bridge-clear").addEventListener("click", () => {
  if (confirm("¿Quitar la clave del puente de este PC? Se desactivará el puente.")) action(() => api("/bridge/key", undefined, "DELETE"));
});

// --- Vincular el móvil: QR con descarga del APK + enlace directo ---------------------------

let pairExpiresAt = 0;

function tickPairing() {
  const left = Math.round((pairExpiresAt - Date.now()) / 1000);
  if (pairExpiresAt === 0) return;
  if (left <= 0) {
    $("#pair-qr").hidden = true;
    $("#pair-expiry").textContent = "El código ha caducado. Genera uno nuevo.";
    pairExpiresAt = 0;
    return;
  }
  $("#pair-expiry").textContent = `Caduca en ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
}

async function newPairing() {
  try {
    const pairing = await api("/pair", {});
    $("#pair-qr").src = pairing.qr;
    $("#pair-qr").hidden = false;
    $("#pair-url").textContent = pairing.url;
    pairExpiresAt = Date.now() + pairing.expires_in * 1000;
    tickPairing();
  } catch (error) {
    $("#pair-expiry").textContent = error.message;
  }
}

$("#pair-new").addEventListener("click", newPairing);
setInterval(tickPairing, 1000);
newPairing();

// Datos manuales (por si el QR no es posible).
let pairing = null;
let tokenShown = false;
$("#token-show").addEventListener("click", () => {
  tokenShown = !tokenShown;
  $("#pair-token").textContent = tokenShown && pairing ? pairing.token : "••••••••";
  $("#token-show").textContent = tokenShown ? "Ocultar token" : "Mostrar token";
});
$("#token-copy").addEventListener("click", async () => {
  if (!pairing) return;
  await navigator.clipboard.writeText(pairing.token);
  $("#token-copy").textContent = "Copiado";
  setTimeout(() => ($("#token-copy").textContent = "Copiar token"), 1500);
});

// --- IA: resumen (la configuración está en la pestaña IA) ---------------------------------------

function paintAi(status) {
  const where = { store: "con la clave guardada", env: "con la clave de una variable de entorno", local: "en este PC" }[status.source];
  $("#ai-status").textContent = status.configured
    ? `Modelo activo: ${status.label} ${where ?? ""}`.trim() + "."
    : `Sin configurar (${status.label}): añade una clave o descarga un modelo local en «Modelos y claves».`;
}

$("#ai-open").addEventListener("click", () => showView("ia"));
api("/ai").then(paintAi, () => {});

// --- Móvil simulado -------------------------------------------------------------------------

startPhone(
  { screen: $("#phone"), dot: $("#ph-dot"), text: $("#ph-text"), speak: $("#preview-speak") },
  {
    onPairing: (p) => {
      pairing = p;
      $("#pair-host").textContent = p.host;
      $("#pair-port").textContent = p.port;
    },
  },
);

refresh();
setInterval(refresh, 2000);

$("#setup-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const box = $("#setup");
  box.dataset.busy = "1";
  $("#setup-error").textContent = "";
  try {
    await api("/bridge", { enabled: true, url: "https://dash.pirueta.online", key: $("#setup-key").value.trim() }, "PUT");
    $("#setup-key").value = "";
    for (let i = 0; i < 20; i++) { // espera a ver si el relé acepta la clave
      await new Promise((r) => setTimeout(r, 750));
      const b = await api("/bridge");
      if (b.state === "online") { delete box.dataset.busy; box.hidden = true; return; }
      if (b.state === "error") throw new Error(b.detail || "El relé no ha aceptado la clave.");
    }
    throw new Error("No se pudo conectar con el relé. Comprueba tu conexión.");
  } catch (e) {
    $("#setup-error").textContent = e.message || String(e);
    delete box.dataset.busy;
  }
});
$("#setup-skip").addEventListener("click", () => {
  try { localStorage.setItem("setup-skipped", "1"); } catch { /* sin almacenamiento */ }
  $("#setup").hidden = true;
});

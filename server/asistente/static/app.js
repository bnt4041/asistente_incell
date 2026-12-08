// Panel de control del asistente. Sin dependencias ni compilación.
import { $, h, api } from "./common.js";
import { startPhone } from "./phone.js";
import { initShortcuts } from "./shortcuts.js";
import { initLauncher } from "./launcher.js";

// --- Pestañas --------------------------------------------------------------------------------

const views = {
  panel: { el: $("#view-panel") },
  shortcuts: { el: $("#view-shortcuts"), init: () => initShortcuts($("#view-shortcuts")) },
  layout: { el: $("#view-layout"), init: () => initLauncher($("#view-layout")) },
};

async function showView(name) {
  for (const [key, view] of Object.entries(views)) view.el.hidden = key !== name;
  document.querySelectorAll("#tabs .tab").forEach((tab) => tab.classList.toggle("on", tab.dataset.view === name));
  const view = views[name];
  if (view.init) view.api ??= view.init();
  await view.api?.show();
}

document.querySelectorAll("#tabs .tab").forEach((tab) => tab.addEventListener("click", () => showView(tab.dataset.view)));

// --- Tema (automático → claro → oscuro) y giro del móvil simulado ------------------------------

const THEME = { auto: ["◐", "automático"], light: ["☀", "claro"], dark: ["☾", "oscuro"] };
function paintThemeButton() {
  const [icon, name] = THEME[window.asistenteTheme.get()];
  $("#theme-toggle").textContent = icon;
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

$("#hook-install").addEventListener("click", () => action(() => api("/hooks", { action: "install" })));
$("#hook-uninstall").addEventListener("click", () => action(() => api("/hooks", { action: "uninstall" })));
$("#speak").addEventListener("change", (event) => action(() => api("/settings", { speak: event.target.checked })));
document.querySelectorAll("[data-test]").forEach((button) =>
  button.addEventListener("click", () => action(() => api("/test", { kind: button.dataset.test }))),
);
$("#open-emulator").addEventListener("click", () =>
  window.open("/emulator", "asistente-emulador", "popup,width=430,height=880"),
);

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
  $("#token-copy").textContent = "Copiado ✓";
  setTimeout(() => ($("#token-copy").textContent = "Copiar token"), 1500);
});

// --- Clave de la IA ---------------------------------------------------------------------------

function paintAi(status) {
  const where = { store: "guardada en el almacén de credenciales", env: "tomada de la variable ANTHROPIC_API_KEY" }[status.source];
  $("#ai-status").textContent = status.configured
    ? `Clave ${where ?? "configurada"} · modelo ${status.model}.`
    : "Sin clave: el botón de IA no funcionará (el orden automático sin IA sí).";
  $("#ai-clear").hidden = status.source !== "store";
}

async function aiCall(path, body, method) {
  try {
    paintAi(await api(path, body, method));
    $("#ai-key").value = "";
  } catch (error) {
    $("#ai-status").textContent = error.message;
  }
}

$("#ai-save").addEventListener("click", () => $("#ai-key").value.trim() && aiCall("/ai", { api_key: $("#ai-key").value }, "PUT"));
$("#ai-clear").addEventListener("click", () => aiCall("/ai", undefined, "DELETE"));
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

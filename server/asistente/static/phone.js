// Móvil simulado: un cliente más del protocolo v1 (mismo que la app Android).
import { h, api, iconEl, icon, glyph, label } from "./common.js";

/**
 * Dibuja un nodo de UI del protocolo v1.
 * @param {object} node
 * @param {{widget?: string, onAction?: (widget: string, action: string, payload: object|undefined) => void}} ctx
 *   `widget`: id del widget que se está pintando; `onAction`: qué hacer al pulsar un botón;
 *   `onExpand(widget)`: abrir el widget a pantalla completa (solo en tarjetas `expandable`);
 *   `fullscreen`: se está pintando la vista a pantalla completa (sin botón de ampliar).
 */
export function renderNode(node, ctx = {}) {
  const type = node.type;
  const kids = () => (node.children || []).map((child) => renderNode(child, ctx));
  if (type === "card") {
    const expand = node.expandable && ctx.onExpand && !ctx.fullscreen
      ? h("button", { type: "button", class: "expand", title: "Pantalla completa", "aria-label": "Pantalla completa", onclick: () => ctx.onExpand(ctx.widget ?? "") }, icon("maximize"))
      : null;
    return h("div", { class: "pcard" },
      node.title || node.icon || expand
        ? h("div", { class: "ptitle" }, node.icon ? glyph(node.icon) : null, h("span", { class: "grow", text: node.title ?? "" }), expand)
        : null,
      kids(),
    );
  }
  if (type === "text") {
    const style = node.style === "muted" || node.style === "strong" || node.style === "big" ? node.style : "";
    return h("div", { class: style === "muted" ? "muted" : style ? `ptext ${style}` : "", text: node.value ?? "" });
  }
  if (type === "row") {
    return h("div", { class: "prow" }, (node.children || []).map((child) => h("div", { class: "pcell" }, renderNode(child, ctx))));
  }
  if (type === "button") {
    if (!node.label || !node.action) return null;
    const style = node.style === "primary" || node.style === "danger" ? node.style : "ghost";
    const button = h("button", {
      type: "button",
      class: `pbtn ${style}${node.selected ? " selected" : ""}`,
      "aria-pressed": style === "ghost" ? String(!!node.selected) : "false",
    }, label(node.icon, node.label));
    button.addEventListener("click", () => ctx.onAction?.(ctx.widget ?? "", node.action, node.payload));
    return button;
  }
  if (type === "stat") {
    return h("div", { class: "pstat" },
      h("span", { class: "k", text: node.label ?? "" }),
      h("span", { text: [node.value, node.unit].filter(Boolean).join(" ") }),
    );
  }
  if (type === "gauge" || type === "progress") {
    const max = node.max > 0 ? node.max : 100;
    const fraction = Math.min(Math.max((node.value ?? 0) / max, 0), 1);
    const fill = h("div", { class: fraction > 0.85 ? "hot" : fraction > 0.65 ? "mid" : "" });
    fill.style.width = `${Math.round(fraction * 100)}%`;
    const shown = type === "gauge" ? `${Math.round(node.value)}${node.unit ?? ""}` : `${Math.round(node.value)}%`;
    return h("div", {},
      h("div", { class: "pgauge-head" }, h("span", { class: "k", text: node.label ?? "" }), h("span", { text: shown })),
      h("div", { class: "bar" }, fill),
    );
  }
  if (type === "list") {
    return h("div", { class: "list" },
      (node.items || []).map((item) =>
        h("div", { class: "pitem" },
          item.tag ? h("span", { class: "tag" }, glyph(item.tag)) : null,
          h("div", { class: "txt" }, h("span", { text: item.title ?? "" }), item.subtitle ? h("small", { text: item.subtitle }) : null),
        ),
      ),
    );
  }
  // Tipo desconocido: se muestra tenue, con sus hijos, para no romper con servidores más nuevos.
  return h("div", { class: "muted small" }, `[${type}]`, kids());
}

const LEVEL_ICONS = { info: "info", success: "circle-check", warning: "triangle-alert", error: "circle-x", attention: "bell" };

// --- timbre de los avisos (sintetizado; los mismos sonidos que la app Android) ---------------------------
export const CHIMES = ["off", "bell", "soft", "alert"];

/** Notas de cada timbre: `f` Hz, `t` inicio (s), `d` duración (s), `k` caída exponencial, `partial` parcial inarmónico. */
export function chimePlan(kind) {
  switch (kind) {
    case "bell":
      return { amp: 0.6, notes: [{ f: 880, t: 0, d: 0.6, k: 5, partial: 2.76 }, { f: 1318.5, t: 0.18, d: 0.6, k: 5, partial: 2.76 }] };
    case "soft":
      return { amp: 0.5, notes: [{ f: 660, t: 0, d: 0.8, k: 4 }] };
    case "alert":
      return { amp: 0.6, notes: [0, 0.22, 0.44].map((t) => ({ f: 1000, t, d: 0.12, k: 0, beep: true })) };
    default:
      return { amp: 0, notes: [] };
  }
}

/** Pausa (ms) antes de leer el aviso en voz alta, para que no se pise con el timbre. */
export const chimeDelay = (kind) => (kind === "alert" ? 600 : CHIMES.includes(kind) && kind !== "off" ? 900 : 0);

let audioContext = null;

export function playChime(kind) {
  const plan = chimePlan(kind);
  if (!plan.notes.length) return;
  try {
    audioContext ??= new (window.AudioContext || window.webkitAudioContext)();
    const ctx = audioContext;
    if (ctx.state === "suspended") ctx.resume();
    const start = ctx.currentTime + 0.02;
    for (const note of plan.notes) {
      for (const [mult, share] of note.partial ? [[1, 1], [note.partial, 0.3]] : [[1, 1]]) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        const peak = (plan.amp * share) / (note.partial ? 1.3 : 1);
        const t0 = start + note.t;
        const t1 = t0 + note.d;
        osc.frequency.value = note.f * mult;
        gain.gain.setValueAtTime(0.0001, t0);
        if (note.beep) {
          gain.gain.linearRampToValueAtTime(peak, t0 + 0.008);
          gain.gain.setValueAtTime(peak, t1 - 0.008);
          gain.gain.linearRampToValueAtTime(0.0001, t1);
        } else {
          gain.gain.linearRampToValueAtTime(peak, t0 + 0.005);
          gain.gain.exponentialRampToValueAtTime(Math.max(0.0001, peak * Math.exp(-note.k)), t1);
        }
        osc.connect(gain).connect(ctx.destination);
        osc.start(t0);
        osc.stop(t1 + 0.05);
      }
    }
  } catch { /* sin audio en este navegador */ }
}

/** Ajustes de pantalla por omisión (los mismos que el servidor): se usan hasta que llega `screen`. */
function defaultScreen() {
  return {
    clock: { enabled: true, idle_seconds: 60, hour24: true, seconds: false },
    notices: { glow: true, blur: true, speak: true, chime: "bell" },
    idle: [],
  };
}

/** Mensaje `screen` del servidor -> ajustes válidos (lo que falte o venga mal se queda por omisión). */
export function normalizeScreen(msg) {
  const base = defaultScreen();
  const clock = msg?.clock ?? {};
  const notices = msg?.notices ?? {};
  const seconds = Number(clock.idle_seconds);
  return {
    clock: {
      enabled: clock.enabled !== false,
      idle_seconds: Number.isFinite(seconds) ? Math.min(3600, Math.max(10, seconds)) : base.clock.idle_seconds,
      hour24: clock.hour24 !== false,
      seconds: clock.seconds === true,
    },
    notices: {
      glow: notices.glow !== false,
      blur: notices.blur !== false,
      speak: notices.speak !== false,
      chime: CHIMES.includes(notices.chime) ? notices.chime : "bell",
    },
    idle: (Array.isArray(msg?.idle) ? msg.idle : [])
      .filter((i) => i && typeof i === "object" && (i.icon || i.text))
      .slice(0, 12)
      .map((i) => ({ icon: String(i.icon ?? ""), text: String(i.text ?? ""), level: LEVEL_ICONS[i.level] ? i.level : "info" })),
  };
}

/** Hora grande y fecha pequeña del reloj en reposo. */
export function clockParts(date, clock) {
  const two = (n) => String(n).padStart(2, "0");
  const hours = clock.hour24 ? two(date.getHours()) : String(date.getHours() % 12 || 12);
  const time = `${hours}:${two(date.getMinutes())}${clock.seconds ? `:${two(date.getSeconds())}` : ""}`;
  const suffix = clock.hour24 ? "" : date.getHours() < 12 ? "AM" : "PM";
  const long = date.toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" });
  return { time, suffix, date: long.charAt(0).toUpperCase() + long.slice(1) };
}

/**
 * Arranca el móvil simulado.
 * @param {{screen: Element, dot: Element, text: Element, speak: HTMLInputElement}} els
 * @param {{name?: string, onPairing?: (p: object) => void}} options
 */
export function startPhone(els, options = {}) {
  const state = {
    socket: null, widgets: [], uis: {}, notices: [], generation: 0, timer: null,
    layout: null, shortcuts: {}, page: 0, bodies: {}, toastTimer: null, orientation: "portrait",
    screen: defaultScreen(), lastTouch: Date.now(),
  };
  let pairing = null;

  const pagerBox = h("div", { class: "pager-box" });
  const noticeLayer = h("div", { class: "notice-layer", hidden: "" });
  const idleLayer = h("div", { class: "idle-layer", hidden: "", "aria-label": "Reloj" });
  els.screen.replaceChildren(pagerBox, idleLayer, noticeLayer);

  const setStatus = (kind, text) => {
    els.dot.className = `dot ${kind}`;
    els.text.textContent = text;
  };

  // --- avisos ----------------------------------------------------------------------------------

  // Un aviso se ve sobre el launcher difuminado (si el ajuste lo permite) y el borde de la pantalla
  // brilla en pulsos con el color de su nivel (si el ajuste lo permite). Se muestra el más reciente,
  // con un contador de los que esperan detrás.
  function renderNotices() {
    const [notice, ...rest] = state.notices;
    if (!notice) {
      noticeLayer.hidden = true;
      noticeLayer.replaceChildren();
      return;
    }
    const { glow, blur } = state.screen.notices;
    noticeLayer.hidden = false;
    noticeLayer.className = `notice-layer ${blur ? "blur" : "dim"} ${notice.level}`;
    noticeLayer.replaceChildren(
      glow ? h("div", { class: "glow", "aria-hidden": "true" }) : null,
      h("div", { class: `notice ${notice.level}`, role: "alertdialog", "aria-label": notice.title },
        h("div", { class: "nicon" }, icon(LEVEL_ICONS[notice.level] ?? "info", { size: "2.2em" })),
        h("div", { class: "ntitle", text: notice.title }),
        notice.body ? h("div", { class: "nbody", text: notice.body }) : null,
        h("div", { class: "row" },
          notice.actions.length
            ? notice.actions.map((a, i) => h("button", { class: i ? "ghost" : "", text: a.label, onclick: () => answer(notice, a.id) }))
            : h("button", { class: "ghost", text: "Cerrar", onclick: () => removeNotice(notice.id) }),
        ),
        rest.length ? h("div", { class: "nmore", text: `+${rest.length} más` }) : null,
      ),
    );
    wake();
  }

  function removeNotice(id) {
    state.notices = state.notices.filter((n) => n.id !== id);
    renderNotices();
  }

  // --- reloj en reposo ---------------------------------------------------------------------------------
  // Si el móvil está parado (nadie lo toca durante `idle_seconds`) se ve un reloj grande con la fecha
  // pequeña y, debajo, los iconos y avisos cortos que ponen las APPs. Un toque o un aviso lo cierran.

  const idleOn = () => !idleLayer.hidden;

  function wake() {
    state.lastTouch = Date.now();
    if (idleOn()) {
      idleLayer.hidden = true;
      idleLayer.replaceChildren();
    }
  }

  function renderIdle() {
    const { clock } = state.screen;
    const now = new Date();
    const parts = clockParts(now, clock);
    // Un desplazamiento mínimo que cambia cada minuto evita que el reloj queme siempre los mismos píxeles.
    const shift = now.getMinutes() % 7;
    idleLayer.style.setProperty("--shift-x", `${(shift - 3) * 2}px`);
    idleLayer.style.setProperty("--shift-y", `${((shift * 3) % 7) - 3}px`);
    idleLayer.replaceChildren(
      h("div", { class: "idle-body" },
        h("div", { class: "idle-time", text: parts.time }, parts.suffix ? h("small", { text: parts.suffix }) : null),
        h("div", { class: "idle-date", text: parts.date }),
        state.screen.idle.length
          ? h("div", { class: "idle-items" },
              state.screen.idle.map((item) =>
                h("span", { class: `idle-item ${item.level}` }, item.icon ? glyph(item.icon) : null, item.text ? h("span", { text: item.text }) : null)),
            )
          : null,
      ),
    );
  }

  function tickIdle() {
    const { clock } = state.screen;
    const busy = state.notices.length > 0 || fs.el || document.hidden;
    const waited = (Date.now() - state.lastTouch) / 1000;
    if (!clock.enabled || busy || waited < clock.idle_seconds) {
      if (idleOn()) wake();
      return;
    }
    idleLayer.hidden = false;
    renderIdle();
  }

  // Cualquier toque o tecla en el móvil simulado lo despierta; el toque que lo despierta no pulsa nada debajo.
  for (const type of ["pointerdown", "keydown", "wheel"]) {
    els.screen.addEventListener(type, (event) => {
      const sleeping = idleOn();
      wake();
      if (sleeping && type === "pointerdown") {
        const swallow = (e) => { e.stopPropagation(); e.preventDefault(); };
        els.screen.addEventListener("click", swallow, { capture: true, once: true });
        setTimeout(() => els.screen.removeEventListener("click", swallow, { capture: true }), 600);
      }
    }, { capture: true });
  }
  setInterval(tickIdle, 1000);

  function send(msg) {
    state.socket?.send(JSON.stringify(msg));
  }

  // Un botón de un widget manda su acción al plugin dueño del widget (igual que la app Android).
  const onWidgetAction = (widget, action, payload) => send({ t: "action", widget, action, payload: payload ?? {} });
  const draw = (id) => renderNode(state.uis[id], { widget: id, onAction: onWidgetAction, onExpand: openFullscreen });

  // --- pantalla completa de un widget (`card.expandable`) ------------------------------------------
  // Muestra el mismo widget, en vivo y más grande, ocupando la pantalla del móvil simulado y, si el
  // navegador lo permite, toda la pantalla del PC. Esc o «Salir» la cierran. Mantiene la pantalla encendida.
  const fs = { id: null, el: null, body: null, lock: null };

  function paintFullscreen() {
    if (!fs.id || !state.uis[fs.id]) return;
    fs.body.replaceChildren(renderNode(state.uis[fs.id], { widget: fs.id, onAction: onWidgetAction, fullscreen: true }));
  }

  function closeFullscreen() {
    if (!fs.el) return;
    fs.el.remove();
    fs.lock?.release?.().catch(() => {});
    Object.assign(fs, { id: null, el: null, body: null, lock: null });
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }

  async function openFullscreen(id) {
    closeFullscreen();
    fs.body = h("div", { class: "fs-body" });
    fs.el = h("div", { class: "fs-overlay", role: "dialog", "aria-label": "Pantalla completa", tabindex: "-1" },
      h("div", { class: "fs-bar" }, h("button", { type: "button", onclick: closeFullscreen }, icon("minimize"), "Salir")),
      fs.body,
    );
    fs.el.addEventListener("keydown", (e) => e.key === "Escape" && closeFullscreen());
    fs.id = id;
    els.screen.append(fs.el);
    paintFullscreen();
    fs.el.focus();
    fs.el.requestFullscreen?.().catch(() => {}); // sin permiso: se queda en la pantalla del móvil simulado
    try { fs.lock = await navigator.wakeLock?.request("screen"); } catch { /* sin pantalla encendida */ }
  }

  document.addEventListener("fullscreenchange", () => { if (fs.el && !document.fullscreenElement) closeFullscreen(); });

  function answer(notice, actionId) {
    send({ t: "action", id: notice.id, action: actionId });
    removeNotice(notice.id);
  }

  function speak(text) {
    if (!els.speak.checked || !("speechSynthesis" in window)) return;
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "es-ES";
    speechSynthesis.speak(utterance);
  }

  function toast(text) {
    els.screen.querySelector(".toast")?.remove();
    clearTimeout(state.toastTimer);
    els.screen.append(h("div", { class: "toast", text }));
    state.toastTimer = setTimeout(() => els.screen.querySelector(".toast")?.remove(), 2500);
  }

  // --- lanzador: páginas con rejilla --------------------------------------------------------------

  // El contenido de un widget se ajusta al tamaño de su casilla: se reduce hasta caber (con un
  // mínimo legible; si aun así no cabe, la casilla se desplaza) y crece un poco si sobra sitio.
  const FIT_MIN = 0.55;
  const FIT_MAX = 1.35;

  function fitBody(body) {
    const tile = body.parentElement;
    const inner = body.firstElementChild;
    if (!tile || !inner || !tile.clientHeight) return;
    const room = tile.clientHeight * 0.98;
    let zoom = 1;
    inner.style.zoom = "1";
    for (let i = 0; i < 5; i++) {
      const height = inner.getBoundingClientRect().height;
      if (!height) return;
      const next = Math.min(FIT_MAX, Math.max(FIT_MIN, zoom * (room / height)));
      if (Math.abs(next - zoom) < 0.01) break;
      zoom = next;
      inner.style.zoom = String(zoom);
    }
    // El texto se reparte de nuevo al cambiar el zoom y la iteración puede quedarse algo grande:
    // se reduce hasta que cabe (o se llega al mínimo).
    for (let i = 0; i < 4 && zoom > FIT_MIN; i++) {
      const height = inner.getBoundingClientRect().height;
      if (height <= room) break;
      zoom = Math.max(FIT_MIN, zoom * (room / height) * 0.99);
      inner.style.zoom = String(zoom);
    }
  }

  const fitQueue = new Set();
  function queueFit(body) {
    if (fitQueue.has(body)) return;
    fitQueue.add(body);
    requestAnimationFrame(() => {
      fitQueue.delete(body);
      fitBody(body);
    });
  }

  // Al cambiar el tamaño de una casilla (girar, redimensionar la ventana) se vuelve a ajustar.
  const fitObserver = new ResizeObserver((entries) => entries.forEach((e) => queueFit(e.target.firstElementChild)));

  function fillWidget(body, id) {
    const active = state.widgets.some((w) => w.id === id);
    if (state.uis[id] && active) body.replaceChildren(draw(id));
    else body.replaceChildren(h("div", { class: "muted small", text: active ? "Sin datos todavía" : "Widget desactivado" }));
    if (body.isConnected) queueFit(body);
  }

  function place(el, tile) {
    el.style.gridColumn = `${tile.x + 1} / span ${tile.w}`;
    el.style.gridRow = `${tile.y + 1} / span ${tile.h}`;
    return el;
  }

  function runShortcut(sc, el) {
    el.classList.add("pressed");
    setTimeout(() => el.classList.remove("pressed"), 250);
    if (sc.target === "pc") {
      send({ t: "action", widget: "shortcuts", action: "run", payload: { id: sc.id } });
      toast(`Enviado al PC: ${sc.label}`);
    } else {
      // En el móvil real se abre la app o la dirección; aquí solo se indica qué ocurriría.
      toast(`En el móvil se abriría: ${sc.label} (${sc.value})`);
    }
  }

  function tileEl(tile) {
    if (tile.type === "shortcut") {
      const sc = state.shortcuts[tile.ref];
      if (!sc) return null;
      const el = h("button", { class: "tile shortcut", title: sc.label },
        iconEl(sc, "ticon"),
        h("span", { class: "tlabel", text: sc.label }),
      );
      if (sc.color) el.style.setProperty("--tile", sc.color);
      el.addEventListener("click", () => runShortcut(sc, el));
      return place(el, tile);
    }
    const body = h("div", { class: "tile-body" });
    (state.bodies[tile.ref] ??= []).push(body);
    fillWidget(body, tile.ref);
    const el = place(h("div", { class: "tile widget" }, body), tile);
    fitObserver.observe(el);
    return el;
  }

  function goTo(index, pager) {
    pager.scrollTo({ left: index * pager.clientWidth, behavior: "smooth" });
  }

  function renderPager() {
    state.bodies = {};
    fitObserver.disconnect();
    if (!state.layout) {
      // Servidor sin lanzador: lista vertical de widgets.
      pagerBox.replaceChildren(
        h("div", { class: "plist" },
          state.widgets.filter((w) => state.uis[w.id]).map((w) => draw(w.id)),
        ),
      );
      return;
    }
    // En horizontal se usa la rejilla horizontal si el diseño la tiene; si no, la vertical.
    const grid = state.orientation === "landscape" && state.layout.landscape ? state.layout.landscape : state.layout;
    const { columns, rows, pages } = grid;
    state.page = Math.min(state.page, pages.length - 1);
    const pager = h("div", { class: "pager" });
    for (const page of pages) {
      const grid = h("div", { class: "page" }, page.tiles.map(tileEl));
      grid.style.setProperty("grid-template-columns", `repeat(${columns}, minmax(0, 1fr))`);
      grid.style.setProperty("grid-template-rows", `repeat(${rows}, minmax(0, 1fr))`);
      pager.append(grid);
    }
    const dots = h("div", { class: "dots" },
      pages.map((page, i) => h("button", { class: "dot-nav", title: page.title, "aria-label": page.title, onclick: () => goTo(i, pager) })),
    );
    const title = h("span", { class: "page-title" });
    const mark = () => {
      dots.querySelectorAll(".dot-nav").forEach((d, i) => d.classList.toggle("on", i === state.page));
      title.textContent = pages[state.page]?.title ?? "";
    };
    pager.addEventListener("scroll", () => {
      const index = Math.round(pager.scrollLeft / Math.max(pager.clientWidth, 1));
      if (index !== state.page) { state.page = index; mark(); }
    });
    pagerBox.replaceChildren(pager, h("div", { class: "pager-foot" }, pages.length > 1 ? dots : null, title));
    mark();
    // Se conserva la página actual al recibir un diseño nuevo.
    requestAnimationFrame(() => pager.scrollTo({ left: state.page * pager.clientWidth, behavior: "instant" }));
  }

  // --- mensajes --------------------------------------------------------------------------------

  function onMessage(msg) {
    switch (msg.t) {
      case "welcome":
      case "widgets":
        state.widgets = msg.widgets;
        renderPager();
        break;
      case "layout":
        state.layout = msg.layout;
        state.shortcuts = Object.fromEntries((msg.shortcuts || []).map((s) => [s.id, s]));
        renderPager();
        break;
      case "widget.state":
        state.uis[msg.widget] = msg.ui;
        if (state.layout) (state.bodies[msg.widget] || []).forEach((body) => fillWidget(body, msg.widget));
        else renderPager();
        if (fs.id === msg.widget) paintFullscreen();
        break;
      case "notify": {
        const notice = { id: msg.id, level: msg.level, title: msg.title, body: msg.body || "", actions: msg.actions || [] };
        const repeated = state.notices.some((n) => n.id === notice.id);
        state.notices = [notice, ...state.notices.filter((n) => n.id !== notice.id)];
        const { chime } = state.screen.notices;
        if (!repeated) playChime(chime);
        if (msg.speak) {
          const words = [notice.title, notice.body].filter(Boolean).join(". ");
          const wait = repeated ? 0 : chimeDelay(chime);
          if (wait) setTimeout(() => speak(words), wait);
          else speak(words);
        }
        if (!notice.actions.length) setTimeout(() => removeNotice(notice.id), 15000);
        renderNotices();
        break;
      }
      case "screen":
        state.screen = normalizeScreen(msg);
        renderNotices();
        tickIdle();
        break;
      case "notify.clear":
        state.notices = state.notices.filter((n) => n.id !== msg.id);
        renderNotices();
        break;
      default:
    }
  }

  function scheduleReconnect(generation) {
    // Solo la conexión vigente puede programar un reintento, y nunca hay más de un temporizador.
    if (generation !== state.generation) return;
    clearTimeout(state.timer);
    state.timer = setTimeout(connect, 3000);
  }

  async function connect() {
    const generation = ++state.generation;
    state.socket?.close();
    state.socket = null;
    try {
      pairing ??= await api("/pairing");
      options.onPairing?.(pairing);
    } catch {
      scheduleReconnect(generation);
      return;
    }
    if (generation !== state.generation) return;

    setStatus("warn", "Conectando…");
    const socket = new WebSocket(`ws://${location.host}/ws`);
    state.socket = socket;
    socket.addEventListener("open", () =>
      socket.send(JSON.stringify({
        t: "hello",
        protocol: 1,
        token: pairing.token,
        features: ["layout", "screen"],
        device: { name: options.name ?? "Vista previa (navegador)", model: navigator.platform || "web", app_version: "panel" },
      })),
    );
    socket.addEventListener("message", (event) => {
      if (generation !== state.generation) return;
      const msg = JSON.parse(event.data);
      if (msg.t === "welcome") setStatus("ok", "Conectado");
      if (msg.t === "error") setStatus("bad", msg.message);
      onMessage(msg);
    });
    socket.addEventListener("close", () => {
      if (generation !== state.generation) return;
      setStatus("bad", "Desconectado");
      scheduleReconnect(generation);
    });
  }

  // La orientación sale de la forma de la pantalla: así gira también al cambiar el tamaño de la ventana.
  new ResizeObserver(() => {
    const orientation = els.screen.clientWidth > els.screen.clientHeight ? "landscape" : "portrait";
    if (orientation === state.orientation) return;
    state.orientation = orientation;
    renderPager();
  }).observe(els.screen);

  setStatus("bad", "Desconectado");
  renderPager();
  connect();
}

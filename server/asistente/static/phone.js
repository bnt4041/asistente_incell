// Móvil simulado: un cliente más del protocolo v1 (mismo que la app Android).
import { h, api } from "./common.js";

export function renderNode(node) {
  const type = node.type;
  if (type === "card") {
    return h("div", { class: "pcard" },
      node.title ? h("div", { class: "ptitle", text: node.title }) : null,
      (node.children || []).map(renderNode),
    );
  }
  if (type === "text") {
    return h("div", { class: node.style === "muted" ? "muted" : "", text: node.value ?? "" });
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
        h("div", { class: "pitem" }, item.title ?? "", item.subtitle ? h("small", { text: item.subtitle }) : null),
      ),
    );
  }
  // Tipo desconocido: se muestra tenue, con sus hijos, para no romper con servidores más nuevos.
  return h("div", { class: "muted small" }, `[${type}]`, (node.children || []).map(renderNode));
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
  };
  let pairing = null;

  const noticesBox = h("div", { class: "notices" });
  const pagerBox = h("div", { class: "pager-box" });
  els.screen.replaceChildren(noticesBox, pagerBox);

  const setStatus = (kind, text) => {
    els.dot.className = `dot ${kind}`;
    els.text.textContent = text;
  };

  // --- avisos ----------------------------------------------------------------------------------

  function renderNotices() {
    noticesBox.replaceChildren(
      ...state.notices.map((n) =>
        h("div", { class: `notice ${n.level}` },
          h("div", { class: "ntitle", text: n.title }),
          n.body ? h("div", { text: n.body }) : null,
          h("div", { class: "row" },
            n.actions.length
              ? n.actions.map((a) => h("button", { text: a.label, onclick: () => answer(n, a.id) }))
              : h("button", { class: "ghost", text: "Cerrar", onclick: () => removeNotice(n.id) }),
          ),
        ),
      ),
    );
  }

  function removeNotice(id) {
    state.notices = state.notices.filter((n) => n.id !== id);
    renderNotices();
  }

  function send(msg) {
    state.socket?.send(JSON.stringify(msg));
  }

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
    if (state.uis[id] && active) body.replaceChildren(renderNode(state.uis[id]));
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
        h("span", { class: "ticon", text: sc.icon || "◻" }),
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
          state.widgets.filter((w) => state.uis[w.id]).map((w) => renderNode(state.uis[w.id])),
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
        break;
      case "notify": {
        const notice = { id: msg.id, level: msg.level, title: msg.title, body: msg.body || "", actions: msg.actions || [] };
        state.notices = [notice, ...state.notices.filter((n) => n.id !== notice.id)];
        if (msg.speak) speak([notice.title, notice.body].filter(Boolean).join(". "));
        if (!notice.actions.length) setTimeout(() => removeNotice(notice.id), 15000);
        renderNotices();
        break;
      }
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
        features: ["layout"],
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

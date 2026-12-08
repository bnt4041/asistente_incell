// Pestaña «Launcher»: diseñador de páginas y rejilla (arrastrar, mover, redimensionar).
import { h, api, iconEl, icon, glyph, label } from "./common.js";

const MAX_PAGES = 8;
const COLUMNS = [2, 8];
const ROWS = [3, 12];

const clamp = (n, low, high) => Math.min(Math.max(n, low), high);
const newId = () => "t" + Math.random().toString(36).slice(2, 8);

export function initLauncher(root) {
  const S = {
    layout: null, saved: "", widgets: [], shortcuts: [], page: 0, selected: null, filter: "", mode: "portrait",
    landscape: null, busy: false, undo: null, ai: { configured: false },
  };
  // Lo que se edita es siempre el diseño vertical. El horizontal se calcula solo a partir de él
  // (mismas páginas) y aquí únicamente se previsualiza.
  const G = () => S.layout;
  const V = () => (S.mode === "landscape" && S.landscape ? S.landscape : S.layout);
  const editable = () => S.mode === "portrait";

  const statusEl = h("p", { class: "muted small", role: "status" });
  const say = (text, bad = false) => {
    statusEl.textContent = text;
    statusEl.className = bad ? "err small" : "muted small";
  };

  const page = () => G().pages[S.page];
  const tileById = (id) => page().tiles.find((t) => t.id === id);
  const dirty = () => JSON.stringify(S.layout) !== S.saved;

  function free(rect, ignoreId) {
    const { columns, rows } = G();
    if (rect.x < 0 || rect.y < 0 || rect.w < 1 || rect.h < 1 || rect.x + rect.w > columns || rect.y + rect.h > rows) return false;
    return page().tiles.every(
      (t) => t.id === ignoreId || rect.x >= t.x + t.w || t.x >= rect.x + rect.w || rect.y >= t.y + t.h || t.y >= rect.y + rect.h,
    );
  }

  function findSpot(w, hgt) {
    const { columns, rows } = G();
    for (let y = 0; y + hgt <= rows; y++) {
      for (let x = 0; x + w <= columns; x++) if (free({ x, y, w, h: hgt })) return { x, y };
    }
    return null;
  }

  // --- acciones sobre el diseño -------------------------------------------------------------

  function addTile(type, ref, at) {
    const { columns, rows } = G();
    // Los widgets empiezan grandes y se encogen hasta caber; los atajos ocupan una celda.
    const sizes = type === "widget"
      ? [[columns, Math.min(3, rows)], [columns, 2], [columns, 1], [Math.ceil(columns / 2), 2], [2, 2], [1, 1]]
      : [[1, 1]];
    for (const [w, hgt] of sizes) {
      const spot = at && free({ ...at, w, h: hgt }) ? at : at ? null : findSpot(w, hgt);
      if (spot) {
        const tile = { id: newId(), type, ref, x: spot.x, y: spot.y, w, h: hgt };
        page().tiles.push(tile);
        S.selected = tile.id;
        say("");
        return render();
      }
    }
    say(at ? "Ahí no cabe: elige una zona libre." : "No queda hueco en esta página.", true);
  }

  function removeTile(id) {
    page().tiles = page().tiles.filter((t) => t.id !== id);
    if (S.selected === id) S.selected = null;
    render();
  }

  function changeSize(which, delta) {
    const next = clamp(G()[which] + delta, ...(which === "columns" ? COLUMNS : ROWS));
    const outside = G().pages.some((p) => p.tiles.some((t) => (which === "columns" ? t.x + t.w : t.y + t.h) > next));
    if (outside) return say("Hay casillas que se saldrían de la rejilla: muévelas o redúcelas primero.", true);
    G()[which] = next;
    say("");
    render();
  }

  function movePage(delta) {
    const to = S.page + delta;
    if (to < 0 || to >= G().pages.length) return;
    const pages = G().pages;
    [pages[S.page], pages[to]] = [pages[to], pages[S.page]];
    S.page = to;
    render();
  }

  function addPage() {
    if (G().pages.length >= MAX_PAGES) return say(`Máximo ${MAX_PAGES} páginas.`, true);
    G().pages.push({ id: "p" + Math.random().toString(36).slice(2, 8), title: `Pantalla ${G().pages.length + 1}`, tiles: [] });
    S.page = G().pages.length - 1;
    S.selected = null;
    render();
  }

  function deletePage() {
    if (G().pages.length === 1) return say("Tiene que haber al menos una página.", true);
    if (page().tiles.length && !confirm(`¿Eliminar «${page().title}» y sus ${page().tiles.length} casillas?`)) return;
    G().pages.splice(S.page, 1);
    S.page = Math.min(S.page, G().pages.length - 1);
    S.selected = null;
    render();
  }

  // --- guardar / cargar ---------------------------------------------------------------------

  async function load({ keepEdits = false } = {}) {
    const [data, ai] = await Promise.all([api("/layout"), api("/ai").catch(() => ({ configured: false }))]);
    S.widgets = data.widgets;
    S.shortcuts = data.shortcuts;
    S.ai = ai;
    if (!keepEdits || !S.layout) {
      S.layout = data.layout;
      S.landscape = data.landscape;
      S.saved = JSON.stringify(data.layout);
      S.page = Math.min(S.page, G().pages.length - 1);
      S.selected = null;
      S.undo = null;
    } else {
      await refreshLandscape();
    }
    render();
  }

  /** Horizontal automático del borrador actual (lo calcula el servidor: una sola fuente de verdad). */
  async function refreshLandscape() {
    try {
      S.landscape = (await api("/layout/preview", S.layout)).landscape;
    } catch (error) {
      S.landscape = null;
      say(error.message, true);
    }
  }

  async function save() {
    try {
      const { layout, landscape } = await api("/layout", S.layout, "PUT");
      S.layout = layout;
      S.landscape = landscape;
      S.saved = JSON.stringify(layout);
      S.undo = null;
      S.page = Math.min(S.page, G().pages.length - 1);
      say("Guardado y enviado al móvil.");
      render();
    } catch (error) {
      say(error.message, true);
    }
  }

  async function reset() {
    if (!confirm("¿Restablecer el launcher al diseño inicial? Se pierde el diseño actual.")) return;
    try {
      const { layout, landscape } = await api("/layout/reset", {});
      S.layout = layout;
      S.landscape = landscape;
      S.saved = JSON.stringify(layout);
      S.undo = null;
      S.page = 0;
      S.selected = null;
      say("Diseño restablecido.");
      render();
    } catch (error) {
      say(error.message, true);
    }
  }

  // --- ordenar automáticamente (IA o sin IA) --------------------------------------------------

  const hintInput = h("input", { type: "text", maxlength: "300", placeholder: "Deseos opcionales: «lo de Claude arriba, atajos por tipo»…", "aria-label": "Deseos para la IA" });

  async function arrange(mode) {
    if (S.busy) return;
    if (mode === "ai" && !S.ai.configured) {
      return say("La IA necesita tu clave de la API de Anthropic: añádela en la pestaña Panel, en «IA para ordenar el launcher».", true);
    }
    S.busy = true;
    say(mode === "ai" ? "La IA está pensando la mejor colocación…" : "Ordenando…");
    render();
    try {
      const result = await api("/layout/arrange", { layout: S.layout, mode, hint: hintInput.value });
      S.undo = JSON.stringify(S.layout);
      S.layout = result.layout;
      S.landscape = result.landscape;
      S.page = 0;
      S.selected = null;
      say(
        mode === "ai"
          ? "Propuesta de la IA aplicada: revísala y pulsa «Guardar y enviar», o «Deshacer»."
          : "Ordenado: revísalo y pulsa «Guardar y enviar», o «Deshacer».",
      );
    } catch (error) {
      say(error.message, true);
    } finally {
      S.busy = false;
      render();
    }
  }

  function undo() {
    if (!S.undo) return;
    S.layout = JSON.parse(S.undo);
    S.undo = null;
    S.page = Math.min(S.page, G().pages.length - 1);
    S.selected = null;
    say("Deshecho.");
    refreshLandscape().then(render);
  }

  // --- piezas de la interfaz ----------------------------------------------------------------

  const grid = h("div", { class: "dgrid", role: "application", "aria-label": "Rejilla de la página" });
  const pagesBar = h("div", { class: "tabs small-tabs" });
  const palette = h("div", { class: "palette" });
  const inspector = h("div", { class: "inspector" });
  const toolbar = h("div", { class: "row wrap toolbar" });
  const aiBar = h("div", { class: "row ai-bar" });
  const search = h("input", { type: "search", placeholder: "Buscar atajo…", "aria-label": "Buscar atajo" });
  search.addEventListener("input", () => { S.filter = search.value.toLowerCase(); renderPalette(); });

  const stepper = (label, which) =>
    h("span", { class: "stepper" },
      label,
      h("button", { type: "button", class: "ghost", text: "−", "aria-label": `Menos ${label}`, onclick: () => changeSize(which, -1) }),
      h("b", { text: String(G()[which]) }),
      h("button", { type: "button", class: "ghost", text: "+", "aria-label": `Más ${label}`, onclick: () => changeSize(which, 1) }),
    );

  async function setMode(mode) {
    S.mode = mode;
    S.selected = null;
    say("");
    if (mode === "landscape") await refreshLandscape();
    S.page = Math.min(S.page, V().pages.length - 1);
    render();
  }

  function renderToolbar() {
    const isDirty = dirty();
    const off = S.busy ? { disabled: "" } : {};
    toolbar.replaceChildren(
      h("span", { class: "seg", role: "group", "aria-label": "Orientación" },
        h("button", { type: "button", class: S.mode === "portrait" ? "on" : "", onclick: () => setMode("portrait") }, label("rectangle-vertical", "Vertical")),
        h("button", { type: "button", class: S.mode === "landscape" ? "on" : "", onclick: () => setMode("landscape") }, label("rectangle-horizontal", "Horizontal")),
      ),
      ...(editable() ? [stepper("Columnas", "columns"), stepper("Filas", "rows")] : []),
      h("span", { class: "grow" }),
      h("span", { class: "dirty", text: isDirty ? "Cambios sin guardar" : "" }),
      h("button", { type: "button", text: "Guardar y enviar al móvil", ...(isDirty && !S.busy ? {} : { disabled: "" }), onclick: save }),
      h("button", { type: "button", class: "ghost", text: "Descartar", ...(isDirty && !S.busy ? {} : { disabled: "" }), onclick: () => { S.layout = JSON.parse(S.saved); S.undo = null; S.selected = null; S.page = Math.min(S.page, G().pages.length - 1); say(""); refreshLandscape().then(render); } }),
      h("button", { type: "button", class: "ghost", text: "Restablecer", ...off, onclick: reset }),
    );
    aiBar.hidden = !editable();
    aiBar.replaceChildren(
      h("button", {
        type: "button", class: "ai", ...off,
        title: S.ai.configured
          ? "La IA reorganiza los widgets y atajos de este diseño (envía solo sus nombres). Es una propuesta: no se guarda hasta que lo hagas."
          : "Necesita un modelo de IA configurado (pestaña IA)",
        onclick: () => arrange("ai"),
      }, label("sparkles", S.busy ? "Pensando…" : "Autoacoplar con IA")),
      hintInput,
      h("button", { type: "button", class: "ghost", text: "Ordenar sin IA", ...off, title: "Coloca los widgets grandes y los atajos en huecos, sin IA", onclick: () => arrange("pack") }),
      ...(S.undo ? [h("button", { type: "button", class: "ghost", ...off, onclick: undo }, label("undo-2", "Deshacer"))] : []),
    );
  }

  function renderPages() {
    pagesBar.replaceChildren(
      ...V().pages.map((p, i) =>
        h("button", { type: "button", class: `tab${i === S.page ? " on" : ""}`, text: p.title, onclick: () => { S.page = i; S.selected = null; render(); } }),
      ),
      ...(editable() ? [h("button", { type: "button", class: "ghost", text: "+ Página", onclick: addPage })] : []),
    );
  }

  const shortcutOf = (ref) => S.shortcuts.find((s) => s.id === ref);
  const widgetOf = (ref) => S.widgets.find((w) => w.id === ref);

  function tileLabel(t) {
    if (t.type === "widget") return { icon: "layout-grid", text: widgetOf(t.ref)?.title ?? t.ref, missing: !widgetOf(t.ref) };
    const s = shortcutOf(t.ref);
    return s ? { icon: s.icon || "app-window", sc: s, text: s.label, missing: false } : { icon: "triangle-alert", text: "Atajo eliminado", missing: true };
  }

  function renderPalette() {
    const item = (type, ref, symbol, text, tag, sc) => {
      const el = h("button", { type: "button", class: "pal-item", draggable: "true", title: "Clic para añadir, o arrástralo a la rejilla" },
        sc ? iconEl(sc, "sc-icon") : h("span", { class: "sc-icon" }, glyph(symbol)), h("span", { class: "what", text }), tag ? h("small", { text: tag }) : null);
      el.addEventListener("click", () => addTile(type, ref));
      el.addEventListener("dragstart", (event) => {
        event.dataTransfer.setData("text/plain", JSON.stringify({ type, ref }));
        event.dataTransfer.effectAllowed = "copy";
      });
      return el;
    };
    const shortcuts = S.shortcuts.filter((s) => s.label.toLowerCase().includes(S.filter));
    palette.replaceChildren(
      h("h3", { text: "Widgets" }),
      ...S.widgets.map((w) => item("widget", w.id, "layout-grid", w.title, "widget")),
      h("h3", { text: "Atajos" }),
      search,
      ...(shortcuts.length
        ? shortcuts.map((s) => item("shortcut", s.id, s.icon || "app-window", s.label, s.target === "pc" ? "PC" : "móvil", s))
        : [h("p", { class: "muted small", text: S.shortcuts.length ? "Sin resultados." : "Crea o añade atajos en la pestaña «Atajos»." })]),
    );
  }

  function renderInspector() {
    const p = page();
    const t = S.selected ? tileById(S.selected) : null;
    const title = h("input", { type: "text", maxlength: "24", value: p.title, "aria-label": "Nombre de la página" });
    title.addEventListener("input", () => {
      p.title = title.value;
      renderPages();
      renderToolbar();
    });
    const pageBox = h("div", { class: "card flat" },
      h("h3", { text: "Página" }),
      title,
      h("div", { class: "row wrap" },
        h("button", { type: "button", class: "ghost", "aria-label": "Mover a la izquierda", onclick: () => movePage(-1) }, icon("chevron-left")),
        h("button", { type: "button", class: "ghost", "aria-label": "Mover a la derecha", onclick: () => movePage(1) }, icon("chevron-right")),
        h("button", { type: "button", class: "ghost danger", text: "Eliminar página", onclick: deletePage }),
      ),
    );
    let tileBox;
    if (t) {
      const label = tileLabel(t);
      const dim = (name, key, max) =>
        h("span", { class: "stepper" }, name,
          h("button", { type: "button", class: "ghost", text: "−", onclick: () => resize(t, key, -1, max) }),
          h("b", { text: String(t[key]) }),
          h("button", { type: "button", class: "ghost", text: "+", onclick: () => resize(t, key, 1, max) }));
      tileBox = h("div", { class: "card flat" },
        h("h3", { text: "Casilla seleccionada" }),
        h("p", { class: "with-icon" }, glyph(label.icon), h("span", { text: label.text })),
        h("div", { class: "row wrap" }, dim("Ancho", "w", G().columns), dim("Alto", "h", G().rows)),
        h("div", { class: "row" }, h("button", { type: "button", class: "ghost danger", text: "Quitar", onclick: () => removeTile(t.id) })),
      );
    } else {
      tileBox = h("p", { class: "muted small", text: "Selecciona una casilla para cambiar su tamaño. Con el teclado: flechas para mover, Mayús+flechas para redimensionar, Supr para quitar." });
    }
    inspector.replaceChildren(pageBox, tileBox);
  }

  function resize(t, key, delta, max) {
    const next = { x: t.x, y: t.y, w: t.w, h: t.h, [key]: t[key] + delta };
    if (next[key] < 1 || next[key] > max || !free(next, t.id)) return say("No cabe con ese tamaño.", true);
    Object.assign(t, next);
    say("");
    render();
  }

  // --- rejilla: pintar e interactuar ----------------------------------------------------------

  function cellAt(clientX, clientY) {
    const rect = grid.getBoundingClientRect();
    const { columns, rows } = G();
    return {
      x: clamp(Math.floor(((clientX - rect.left) / rect.width) * columns), 0, columns - 1),
      y: clamp(Math.floor(((clientY - rect.top) / rect.height) * rows), 0, rows - 1),
    };
  }

  const place = (el, r) => {
    el.style.gridColumn = `${r.x + 1} / span ${r.w}`;
    el.style.gridRow = `${r.y + 1} / span ${r.h}`;
    return el;
  };

  function drag(event, t, mode) {
    event.preventDefault();
    event.stopPropagation();
    S.selected = t.id;
    const origin = cellAt(event.clientX, event.clientY);
    const grab = { dx: origin.x - t.x, dy: origin.y - t.y };
    const ghost = h("div", { class: "dghost ok" });
    let target = { x: t.x, y: t.y, w: t.w, h: t.h };
    let moved = false;
    const tileEl = event.currentTarget.closest(".dtile");
    tileEl.classList.add("dragging");
    grid.append(place(ghost, target));
    for (const other of grid.querySelectorAll(".dtile.sel")) other.classList.remove("sel");
    tileEl.classList.add("sel");

    const move = (e) => {
      const c = cellAt(e.clientX, e.clientY);
      const { columns, rows } = G();
      target = mode === "move"
        ? { x: clamp(c.x - grab.dx, 0, columns - t.w), y: clamp(c.y - grab.dy, 0, rows - t.h), w: t.w, h: t.h }
        : { x: t.x, y: t.y, w: clamp(c.x - t.x + 1, 1, columns - t.x), h: clamp(c.y - t.y + 1, 1, rows - t.y) };
      moved = true;
      ghost.className = `dghost ${free(target, t.id) ? "ok" : "bad"}`;
      place(ghost, target);
    };
    const finish = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
      if (moved && free(target, t.id)) {
        Object.assign(t, target);
        say("");
      } else if (moved) say("Ahí no cabe: la casilla vuelve a su sitio.", true);
      render();
      // El arrastre cancela el foco por defecto: se devuelve para poder usar el teclado (Supr, flechas).
      grid.querySelector(`[data-id="${t.id}"]`)?.focus({ preventScroll: true });
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", finish);
  }

  function onKey(event, t) {
    const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      return removeTile(t.id);
    }
    const dir = arrows[event.key];
    if (!dir) return;
    event.preventDefault();
    const next = event.shiftKey ? { x: t.x, y: t.y, w: t.w + dir[0], h: t.h + dir[1] } : { x: t.x + dir[0], y: t.y + dir[1], w: t.w, h: t.h };
    if (free(next, t.id)) {
      Object.assign(t, next);
      S.selected = t.id;
      render();
      grid.querySelector(`[data-id="${t.id}"]`)?.focus();
    }
  }

  function renderGrid() {
    const view = V();
    const { columns, rows } = view;
    const live = editable();
    grid.style.setProperty("grid-template-columns", `repeat(${columns}, minmax(0, 1fr))`);
    grid.style.setProperty("grid-template-rows", `repeat(${rows}, minmax(0, 1fr))`);
    const cells = [];
    for (let y = 0; y < rows; y++) for (let x = 0; x < columns; x++) cells.push(place(h("div", { class: "dcell" }), { x, y, w: 1, h: 1 }));
    const tiles = (view.pages[Math.min(S.page, view.pages.length - 1)]?.tiles ?? []).map((t) => {
      const label = tileLabel(t);
      const el = h("div", { class: `dtile ${t.type}${t.id === S.selected && live ? " sel" : ""}${label.missing ? " missing" : ""}${live ? "" : " ro"}`, ...(live ? { tabindex: "0" } : {}), "data-id": t.id, title: label.text },
        label.sc ? iconEl(label.sc, "ticon") : h("span", { class: "ticon" }, glyph(label.icon)),
        h("span", { class: "tlabel", text: label.text }),
        live ? h("span", { class: "dhandle", title: "Arrastra para cambiar el tamaño" }) : null,
      );
      if (!live) return place(el, t);
      el.addEventListener("pointerdown", (e) => (e.target.classList.contains("dhandle") ? drag(e, t, "resize") : drag(e, t, "move")));
      el.addEventListener("keydown", (e) => onKey(e, t));
      el.addEventListener("focus", () => {
        if (S.selected !== t.id) { S.selected = t.id; renderInspector(); grid.querySelectorAll(".dtile.sel").forEach((n) => n.classList.remove("sel")); el.classList.add("sel"); }
      });
      return place(el, t);
    });
    grid.replaceChildren(...cells, ...tiles);
  }

  grid.addEventListener("dragover", (event) => { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; });
  grid.addEventListener("drop", (event) => {
    event.preventDefault();
    try {
      const { type, ref } = JSON.parse(event.dataTransfer.getData("text/plain"));
      if (["widget", "shortcut"].includes(type) && typeof ref === "string") addTile(type, ref, cellAt(event.clientX, event.clientY));
    } catch { /* arrastre ajeno al diseñador */ }
  });
  grid.addEventListener("pointerdown", (event) => {
    if (event.target === grid || event.target.classList.contains("dcell")) {
      if (S.selected) { S.selected = null; render(); }
    }
  });

  function render() {
    renderToolbar();
    const live = editable();
    // En horizontal no se edita: es la vista previa de lo que el móvil mostrará al girarlo.
    palette.hidden = !live;
    inspector.hidden = !live;
    wideNote.hidden = live;
    grid.classList.toggle("landscape", !live);
    renderPages();
    if (live) {
      renderPalette();
      renderInspector();
    }
    renderGrid();
  }

  const wideNote = h("div", { class: "card flat wide-note", hidden: "" },
    h("h3", { text: "Vista previa horizontal" }),
    h("p", { class: "muted", text: "El horizontal se calcula solo a partir del vertical: las páginas son las mismas y los widgets se recolocan para aprovechar la pantalla ancha (dos widgets apilados pasan a ir lado a lado). Para cambiarlo, edita el vertical." }),
    h("p", { class: "muted small", text: "Así lo verá el móvil al girarlo." }),
  );
  const designerEl = h("div", { class: "designer" }, palette, grid, wideNote, inspector);

  root.replaceChildren(
    h("article", { class: "card" },
      h("h2", { text: "Diseñar el launcher" }),
      h("p", { class: "muted small", text: "Diseña las páginas en vertical: arrastra widgets y atajos a la rejilla, muévelos y estira la esquina para cambiar su tamaño. En horizontal el móvil usa las mismas páginas, recolocadas automáticamente. También puedes pedirle a la IA que lo ordene." }),
      toolbar, aiBar, pagesBar, statusEl, designerEl,
    ),
  );

  return {
    /** Se llama al mostrar la pestaña: refresca atajos y widgets sin perder lo que se esté editando. */
    async show() {
      try {
        await load({ keepEdits: Boolean(S.layout) && dirty() });
      } catch (error) {
        say(error.message, true);
      }
    },
  };
}

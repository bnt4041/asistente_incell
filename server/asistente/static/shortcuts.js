// Pestaña «Atajos»: crear, editar y probar atajos, y añadir los predefinidos.
import { h, api, iconEl, glyph } from "./common.js";

const KINDS = {
  pc: [
    ["app", "Aplicación"],
    ["url", "Dirección web"],
    ["keys", "Combinación de teclas"],
    ["command", "Comando"],
  ],
  phone: [
    ["app", "Aplicación (paquete Android)"],
    ["url", "Dirección"],
  ],
};

const HINTS = {
  "pc/app": "Elige una aplicación instalada o escribe la ruta completa de un .exe.",
  "pc/url": "https://… · mailto:… · ms-settings:…",
  "pc/keys": "Ejemplos: ctrl+shift+t · win+d · alt+tab · playpause · f11",
  "pc/command": "Se ejecuta sin shell: programa y argumentos. Ejemplo: \"C:\\Program Files\\App\\app.exe\" --opcion",
  "phone/app": "Nombre del paquete, p. ej. com.android.chrome",
  "phone/url": "https://… · mailto:… · tel:… · geo:…",
};

// Teclas del navegador → nombres que entiende el servidor.
const NAMED_KEYS = {
  Escape: "esc", " ": "space", ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down",
  Enter: "enter", Tab: "tab", Backspace: "backspace", Delete: "delete", Insert: "insert", Home: "home",
  End: "end", PageUp: "pageup", PageDown: "pagedown", PrintScreen: "printscreen",
};

function comboFromEvent(event) {
  let key = NAMED_KEYS[event.key];
  if (!key && /^F\d{1,2}$/.test(event.key)) key = event.key.toLowerCase();
  if (!key && /^Key[A-Z]$/.test(event.code)) key = event.code.slice(3).toLowerCase();
  if (!key && /^Digit\d$/.test(event.code)) key = event.code.slice(5);
  if (!key) return null; // solo modificadores o tecla no soportada
  const mods = [event.ctrlKey && "ctrl", event.altKey && "alt", event.shiftKey && "shift", event.metaKey && "win"];
  return [...mods.filter(Boolean), key].join("+");
}

export function initShortcuts(root) {
  const state = { shortcuts: [], catalog: null, apps: null, editing: null, selected: new Set() };

  // --- lista --------------------------------------------------------------------------------
  const listEl = h("ul", { class: "list shortcut-list" });
  const emptyEl = h("p", { class: "muted", text: "Todavía no tienes atajos. Añade los predefinidos de abajo o crea uno propio." });
  const statusEl = h("p", { class: "muted small", role: "status" });

  const describe = (s) =>
    s.kind === "keys" ? `Teclas: ${s.value}` : s.kind === "app" ? `App: ${s.value}` : s.kind === "url" ? s.value : `Comando: ${s.value}`;

  function renderList() {
    listEl.replaceChildren(
      ...state.shortcuts.map((s) =>
        h("li", {},
          iconEl(s, "sc-icon"),
          h("span", { class: "what" },
            s.label,
            h("small", { text: `${s.target === "pc" ? "PC" : "Móvil"} · ${describe(s)}` }),
          ),
          s.target === "pc" ? h("button", { class: "ghost", text: "Probar", onclick: () => test(s) }) : null,
          h("button", { class: "ghost", text: "Editar", onclick: () => edit(s) }),
          h("button", { class: "ghost danger", text: "Borrar", onclick: () => remove(s) }),
        ),
      ),
    );
    emptyEl.hidden = state.shortcuts.length > 0;
  }

  async function reload() {
    state.shortcuts = (await api("/shortcuts")).shortcuts;
    renderList();
  }

  async function test(s) {
    statusEl.textContent = `Ejecutando «${s.label}»…`;
    try {
      await api(`/shortcuts/${s.id}/run`, {});
      statusEl.textContent = `«${s.label}» ejecutado en el PC.`;
    } catch (error) {
      statusEl.textContent = error.message;
    }
  }

  async function remove(s) {
    if (!confirm(`¿Borrar el atajo «${s.label}»? También desaparecerá del launcher.`)) return;
    try {
      await api(`/shortcuts/${s.id}`, undefined, "DELETE");
      if (state.editing === s.id) resetForm();
      await Promise.all([reload(), loadCatalog()]);
    } catch (error) {
      statusEl.textContent = error.message;
    }
  }

  // --- formulario ---------------------------------------------------------------------------
  const f = {
    label: h("input", { type: "text", maxlength: "40", placeholder: "Nombre", "aria-label": "Nombre" }),
    icon: h("input", { type: "text", maxlength: "32", placeholder: "globe, 🌐…", class: "icon-input", title: "Nombre de un icono (globe, mail, monitor, scissors…) o un emoji", "aria-label": "Icono (nombre o emoji)" }),
    useColor: h("input", { type: "checkbox", "aria-label": "Usar color" }),
    color: h("input", { type: "color", value: "#8ab4f8", "aria-label": "Color" }),
    target: h("select", { "aria-label": "Destino" },
      h("option", { value: "pc", text: "Se ejecuta en el PC" }),
      h("option", { value: "phone", text: "Se ejecuta en el móvil" }),
    ),
    kind: h("select", { "aria-label": "Tipo" }),
    value: h("input", { type: "text", maxlength: "500", "aria-label": "Valor", autocomplete: "off" }),
    apps: h("select", { "aria-label": "Aplicaciones instaladas" }),
    capture: h("button", { type: "button", class: "ghost", text: "Grabar teclas" }),
  };
  const hintEl = h("p", { class: "muted small" });
  const formError = h("p", { class: "err", role: "alert" });
  const saveBtn = h("button", { type: "button", text: "Crear atajo" });
  const cancelBtn = h("button", { type: "button", class: "ghost", text: "Cancelar", hidden: "" });
  const formTitle = h("h2", { text: "Nuevo atajo" });

  function syncKinds() {
    const target = f.target.value;
    const previous = f.kind.value;
    f.kind.replaceChildren(...KINDS[target].map(([v, t]) => h("option", { value: v, text: t })));
    if (KINDS[target].some(([v]) => v === previous)) f.kind.value = previous;
    const key = `${target}/${f.kind.value}`;
    hintEl.textContent = HINTS[key];
    f.apps.hidden = key !== "pc/app";
    f.capture.hidden = key !== "pc/keys";
    if (key === "pc/app") loadApps();
  }

  async function loadApps() {
    if (state.apps) return;
    f.apps.replaceChildren(h("option", { value: "", text: "Buscando aplicaciones…" }));
    try {
      state.apps = (await api("/apps")).apps;
    } catch {
      state.apps = [];
    }
    f.apps.replaceChildren(
      h("option", { value: "", text: "— Elegir una aplicación instalada —" }),
      ...state.apps.map((a) => h("option", { value: a.id, text: a.name })),
    );
  }

  f.target.addEventListener("change", syncKinds);
  f.kind.addEventListener("change", syncKinds);
  f.apps.addEventListener("change", () => {
    if (!f.apps.value) return;
    f.value.value = f.apps.value;
    if (!f.label.value) f.label.value = f.apps.selectedOptions[0].text;
  });
  f.capture.addEventListener("click", () => {
    f.capture.textContent = "Pulsa la combinación… (Esc cancela)";
    const stop = () => {
      window.removeEventListener("keydown", onKey, true);
      f.capture.textContent = "Grabar teclas";
    };
    function onKey(event) {
      event.preventDefault();
      event.stopPropagation();
      if (event.key === "Escape" && !event.ctrlKey && !event.altKey && !event.shiftKey) return stop();
      const combo = comboFromEvent(event);
      if (!combo) return;
      f.value.value = combo;
      stop();
    }
    window.addEventListener("keydown", onKey, true);
  });

  function resetForm() {
    state.editing = null;
    f.label.value = f.icon.value = f.value.value = "";
    f.useColor.checked = false;
    f.target.value = "pc";
    syncKinds();
    f.kind.value = "app";
    syncKinds();
    formTitle.textContent = "Nuevo atajo";
    saveBtn.textContent = "Crear atajo";
    cancelBtn.hidden = true;
    formError.textContent = "";
  }

  function edit(s) {
    state.editing = s.id;
    f.label.value = s.label;
    f.icon.value = s.icon;
    f.useColor.checked = Boolean(s.color);
    if (s.color) f.color.value = s.color;
    f.target.value = s.target;
    syncKinds();
    f.kind.value = s.kind;
    syncKinds();
    f.value.value = s.value;
    formTitle.textContent = `Editar «${s.label}»`;
    saveBtn.textContent = "Guardar cambios";
    cancelBtn.hidden = false;
    formError.textContent = "";
    f.label.scrollIntoView({ block: "center" });
  }

  saveBtn.addEventListener("click", async () => {
    const body = {
      label: f.label.value, icon: f.icon.value, color: f.useColor.checked ? f.color.value : "",
      target: f.target.value, kind: f.kind.value, value: f.value.value,
    };
    try {
      if (state.editing) await api(`/shortcuts/${state.editing}`, body, "PUT");
      else await api("/shortcuts", body);
      resetForm();
      await Promise.all([reload(), loadCatalog()]);
    } catch (error) {
      formError.textContent = error.message;
    }
  });
  cancelBtn.addEventListener("click", resetForm);

  // --- catálogo -----------------------------------------------------------------------------
  const catalogEl = h("div", { class: "catalog" });
  const addBtn = h("button", { type: "button", text: "Añadir seleccionados", disabled: "" });
  const allBtn = h("button", { type: "button", class: "ghost", text: "Marcar los disponibles" });
  const catalogStatus = h("p", { class: "muted small", role: "status" });

  function renderCatalog() {
    const groups = new Map();
    for (const entry of state.catalog) {
      if (!groups.has(entry.group)) groups.set(entry.group, []);
      groups.get(entry.group).push(entry);
    }
    catalogEl.replaceChildren(
      ...[...groups].map(([group, entries]) =>
        h("div", { class: "catalog-group" },
          h("h3", { text: group }),
          h("div", { class: "chips" },
            entries.map((e) => {
              const disabled = e.added || !e.available;
              const input = h("input", { type: "checkbox", ...(disabled ? { disabled: "" } : {}) });
              input.checked = state.selected.has(e.key);
              input.addEventListener("change", () => {
                if (input.checked) state.selected.add(e.key); else state.selected.delete(e.key);
                addBtn.disabled = state.selected.size === 0;
                addBtn.textContent = state.selected.size ? `Añadir ${state.selected.size} seleccionados` : "Añadir seleccionados";
              });
              return h("label", { class: `chip${disabled ? " off" : ""}`, title: e.added ? "Ya añadido" : e.available ? e.label : "No encontrada en este PC" },
                input, glyph(e.icon), ` ${e.label}`, e.added ? " ✓" : "");
            }),
          ),
        ),
      ),
    );
  }

  async function loadCatalog(refresh = false) {
    catalogStatus.textContent = "Buscando aplicaciones instaladas…";
    try {
      state.catalog = (await api(`/shortcuts/catalog${refresh ? "?refresh=true" : ""}`)).catalog;
      state.selected = new Set([...state.selected].filter((k) => state.catalog.some((e) => e.key === k && e.available && !e.added)));
      catalogStatus.textContent = "";
      renderCatalog();
      addBtn.disabled = state.selected.size === 0;
    } catch (error) {
      catalogStatus.textContent = error.message;
    }
  }

  allBtn.addEventListener("click", () => {
    for (const e of state.catalog ?? []) if (e.available && !e.added) state.selected.add(e.key);
    addBtn.disabled = state.selected.size === 0;
    addBtn.textContent = `Añadir ${state.selected.size} seleccionados`;
    renderCatalog();
  });
  addBtn.addEventListener("click", async () => {
    try {
      const result = await api("/shortcuts/presets", { keys: [...state.selected] });
      state.selected.clear();
      addBtn.textContent = "Añadir seleccionados";
      catalogStatus.textContent = `${result.added.length} atajos añadidos.`;
      await Promise.all([reload(), loadCatalog()]);
      catalogStatus.textContent = `${result.added.length} atajos añadidos.`;
    } catch (error) {
      catalogStatus.textContent = error.message;
    }
  });

  // --- montaje ------------------------------------------------------------------------------
  root.replaceChildren(
    h("article", { class: "card" }, h("h2", { text: "Mis atajos" }), listEl, emptyEl, statusEl),
    h("article", { class: "card" },
      formTitle,
      h("div", { class: "form-grid" },
        h("label", {}, "Nombre", f.label),
        h("label", {}, "Icono", f.icon),
        h("label", { class: "color-row" }, f.useColor, "Color", f.color),
        h("label", {}, "Destino", f.target),
        h("label", {}, "Tipo", f.kind),
        h("label", { class: "wide" }, "Valor", f.value),
        h("label", { class: "wide" }, f.apps),
      ),
      h("div", { class: "row" }, f.capture),
      hintEl, formError,
      h("div", { class: "row" }, saveBtn, cancelBtn),
    ),
    h("article", { class: "card" },
      h("h2", { text: "Atajos predefinidos" }),
      h("p", { class: "muted small", text: "Las aplicaciones del PC se buscan entre las instaladas; las que no se encuentran aparecen apagadas." }),
      catalogEl, catalogStatus,
      h("div", { class: "row wrap" }, addBtn, allBtn, h("button", { type: "button", class: "ghost", text: "Volver a buscar apps", onclick: () => { state.apps = null; loadCatalog(true); } })),
    ),
  );
  resetForm();

  return {
    /** Se llama al mostrar la pestaña. */
    async show() {
      await reload();
      if (!state.catalog) await loadCatalog();
    },
  };
}

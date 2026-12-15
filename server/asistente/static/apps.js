// Pestaña «APPs»: catálogo, instalación desde repositorio/zip, activación con permisos y creación con IA.
// Todo el contenido que viene de fuera (nombres, descripciones, código) se inserta con textContent.
import { h, api, glyph, label } from "./common.js";

const LEVEL = {
  builtin: ["Incluida", "ok"],
  safe: ["Código revisado: solo usa el SDK", "ok"],
  advanced: ["Código avanzado: puede tocar tu PC", "bad"],
};

export function initApps(root) {
  const state = { data: null, open: new Set(), remote: null, review: null };

  const status = h("p", { class: "muted small", role: "status" });
  const say = (text, bad = false) => { status.textContent = text; status.className = bad ? "err small" : "muted small"; };

  // --- instalación (revisión previa, común a URL, zip, catálogo e IA) ---------------------------
  const reviewBox = h("div", { class: "review", hidden: "" });

  function codeView(sources) {
    return h("details", { class: "code" },
      h("summary", { text: "Ver el código completo antes de instalar" }),
      Object.entries(sources ?? {}).map(([name, text]) => h("div", {}, h("div", { class: "muted small", text: name }), h("pre", { text }))),
    );
  }

  function showReview(rev) {
    state.review = rev;
    const m = rev.manifest;
    const advanced = rev.level !== "safe";
    const risk = h("input", { type: "checkbox" });
    const install = h("button", { type: "button", text: "Instalar (quedará desactivada)", ...(advanced ? { disabled: "" } : {}) });
    risk.addEventListener("change", () => { install.disabled = !risk.checked; });
    install.addEventListener("click", async () => {
      install.disabled = true;
      try {
        await api("/store/install", { token: rev.token, accept_risk: advanced && risk.checked });
        reviewBox.hidden = true;
        say(`«${m.name}» instalada. Actívala en «Mis APPs» cuando quieras.`);
        await load();
      } catch (error) {
        say(error.message, true);
        install.disabled = false;
      }
    });
    reviewBox.replaceChildren(
      h("h3", { class: "with-icon" }, glyph(m.icon), h("span", { text: `Revisar antes de instalar: ${m.name} ${m.version}` })),
      h("p", { class: "muted small", text: [m.author && `de ${m.author}`, rev.source && `origen: ${rev.source}`, `${(rev.size / 1024).toFixed(1)} KB`].filter(Boolean).join(" · ") }),
      m.description ? h("p", { text: m.description }) : null,
      h("p", { class: `badge ${LEVEL[rev.level][1]}`, text: LEVEL[rev.level][0] }),
      advanced
        ? h("div", { class: "warnbox" },
            h("strong", { text: "Atención: " }),
            "esta APP se ejecutaría con los mismos permisos que tu usuario de Windows. Instálala solo si confías en quien la escribió y has leído el código.",
            h("ul", {}, Object.entries(rev.lint).flatMap(([file, r]) => r.issues.map((i) => h("li", { text: `${file}${i.line ? `:${i.line}` : ""} — ${i.message}` })))))
        : null,
      h("p", { class: "muted small", text: m.permissions.length ? "Pedirá estos permisos al activarla:" : "No pide ningún permiso." }),
      h("ul", { class: "perms" }, m.permissions.map((p) => h("li", { text: p.text }))),
      m.network.length ? h("p", { class: "muted small", text: `Sitios web a los que podrá acceder: ${m.network.join(", ")}` }) : null,
      h("p", { class: "muted small mono", text: `SHA-256 ${rev.sha256.slice(0, 16)}…` }),
      codeView(rev.sources),
      advanced ? h("label", { class: "switch-row small" }, risk, "He leído el código y asumo el riesgo") : null,
      h("div", { class: "row" }, install, h("button", { type: "button", class: "ghost", text: "Cancelar", onclick: () => { reviewBox.hidden = true; } })),
    );
    reviewBox.hidden = false;
    reviewBox.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  async function inspect(url, subdir = "", sha256 = "") {
    say("Descargando y revisando la APP…");
    try {
      showReview(await api("/store/inspect", { url, subdir, ...(sha256 ? { sha256 } : {}) }));
      say("");
    } catch (error) {
      reviewBox.hidden = true;
      say(error.message, true);
    }
  }

  const urlInput = h("input", { type: "text", placeholder: "https://github.com/usuario/mi-app  (o un .zip)", "aria-label": "Dirección de la APP", class: "grow" });
  const fileInput = h("input", { type: "file", accept: ".zip,application/zip", hidden: "" });
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    say("Revisando el zip…");
    try {
      const response = await fetch("/admin/store/inspect-zip", {
        method: "POST", headers: { "X-Asistente-Admin": "1", "Content-Type": "application/zip" }, body: await file.arrayBuffer(),
      });
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || response.statusText);
      showReview(await response.json());
      say("");
    } catch (error) {
      say(error.message, true);
    }
  });

  // --- crear con IA --------------------------------------------------------------------------------
  const prompt = h("textarea", { rows: "4", maxlength: "1500", placeholder: "Ej.: Una APP «Pomodoro» con un botón para empezar un temporizador de 25 minutos, que me avise al terminar y muestre las sesiones de hoy.", "aria-label": "Describe la APP" });
  const generate = h("button", { type: "button" }, label("sparkles", "Crear con IA"));
  generate.addEventListener("click", async () => {
    generate.disabled = true;
    say("La IA está escribiendo la APP (puede tardar medio minuto)…");
    try {
      showReview(await api("/store/generate", { prompt: prompt.value }));
      say("Revisa el código que ha escrito la IA antes de instalarlo.");
    } catch (error) {
      say(error.message, true);
    } finally {
      generate.disabled = false;
    }
  });

  // --- mis APPs ------------------------------------------------------------------------------------
  const listEl = h("div", { class: "apps" });

  function settingsForm(app) {
    const inputs = app.settings.map((s) => {
      const value = app.settings_values[s.key];
      let input;
      if (s.type === "select" || s.type === "ai_model") {
        input = h("select", {}, s.options.map((o) => h("option", { value: o.value, text: o.label })));
        input.value = value;
      } else if (s.type === "bool") {
        input = h("input", { type: "checkbox" });
        input.checked = !!value;
      } else {
        input = h("input", { type: s.type === "number" ? "number" : "text", value: String(value ?? "") });
      }
      return [s, input];
    });
    const msg = h("span", { class: "muted small" });
    const save = h("button", { type: "button", text: "Guardar ajustes" });
    save.addEventListener("click", async () => {
      const values = {};
      for (const [s, input] of inputs) {
        values[s.key] = s.type === "bool" ? input.checked : s.type === "number" ? Number(input.value) : input.value;
      }
      try {
        await api(`/store/${app.id}/settings`, { values }, "PUT");
        msg.textContent = "Guardado.";
        await load();
      } catch (error) {
        msg.textContent = error.message;
      }
    });
    return h("div", { class: "settings-form" },
      inputs.map(([s, input]) => h("label", { class: s.type === "bool" ? "switch-row" : "" }, s.type === "bool" ? input : null, s.label, s.type === "bool" ? null : input)),
      h("div", { class: "row" }, save, msg),
    );
  }

  async function codeOf(app, holder) {
    if (holder.childElementCount) { holder.replaceChildren(); return; }
    try {
      const { files } = await api(`/store/${app.id}/source`);
      holder.replaceChildren(...Object.entries(files).map(([name, text]) => h("div", {}, h("div", { class: "muted small", text: name }), h("pre", { text }))));
    } catch (error) {
      say(error.message, true);
    }
  }

  function permissionPrompt(app) {
    const accept = h("button", { type: "button", text: "Aceptar y activar" });
    const box = h("div", { class: "warnbox" },
      h("strong", { text: `«${app.name}» pedirá permiso para:` }),
      h("ul", { class: "perms" }, app.permissions.map((p) => h("li", { text: p.text }))),
      app.network.length ? h("p", { class: "small", text: `Sitios web: ${app.network.join(", ")}` }) : null,
      app.level === "advanced" ? h("p", { class: "err small", text: "Su código usa cosas avanzadas: puede hacer más de lo que dicen estos permisos." }) : null,
      h("div", { class: "row" }, accept, h("button", { type: "button", class: "ghost", text: "Cancelar", onclick: () => { state.open.delete(`perm:${app.id}`); render(); } })),
    );
    accept.addEventListener("click", async () => {
      try {
        await api(`/store/${app.id}/enable`, { granted: app.permissions.map((p) => p.id) });
        state.open.delete(`perm:${app.id}`);
        say(`«${app.name}» activada. Añádela al launcher para usarla desde el móvil.`);
        await load();
      } catch (error) {
        say(error.message, true);
      }
    });
    return box;
  }

  function appCard(app) {
    const codeHolder = h("div", { class: "code" });
    const [levelText, levelClass] = LEVEL[app.level] ?? LEVEL.safe;
    const buttons = [];
    if (app.enabled) {
      buttons.push(
        h("button", { type: "button", text: "＋ Añadir al launcher", title: "Pone su casilla en el primer hueco libre", onclick: async () => {
          try { await api(`/store/${app.id}/pin`, {}); say(`Casilla de «${app.name}» añadida al launcher (pestaña Launcher para moverla).`); } catch (error) { say(error.message, true); }
        } }),
        h("button", { type: "button", class: "ghost", text: "Desactivar", onclick: async () => { await api(`/store/${app.id}/disable`, {}); await load(); } }),
      );
    } else {
      buttons.push(h("button", { type: "button", text: "Activar", onclick: () => { state.open.add(`perm:${app.id}`); render(); } }));
    }
    if (app.settings.length) buttons.push(h("button", { type: "button", class: "ghost", text: "Ajustes", onclick: () => { const k = `set:${app.id}`; state.open.has(k) ? state.open.delete(k) : state.open.add(k); render(); } }));
    buttons.push(
      h("button", { type: "button", class: "ghost", text: "Ver código", onclick: () => codeOf(app, codeHolder) }),
      h("a", { class: "btn ghost", href: `/admin/store/${encodeURIComponent(app.id)}/export`, download: `${app.id}.zip`, text: "Exportar .zip" }),
    );
    if (!app.builtin) {
      buttons.push(h("button", { type: "button", class: "ghost danger", text: "Quitar", onclick: async () => {
        if (!confirm(`¿Quitar «${app.name}»? Se borrarán sus ficheros y sus datos.`)) return;
        try { await api(`/store/${app.id}`, undefined, "DELETE"); await load(); } catch (error) { say(error.message, true); }
      } }));
    }
    return h("article", { class: `app-card${app.enabled ? " on" : ""}` },
      h("div", { class: "app-head" },
        h("span", { class: "app-icon" }, glyph(app.icon)),
        h("div", { class: "what" },
          h("strong", { text: app.name }), h("small", { text: ` v${app.version}${app.author ? ` · ${app.author}` : ""}` }),
          h("div", {}, h("span", { class: `badge ${levelClass}`, text: levelText }), " ", h("span", { class: `badge ${app.enabled ? "ok" : "off"}`, text: app.enabled ? "Activa" : "Desactivada" })),
        ),
      ),
      app.description ? h("p", { class: "muted small", text: app.description }) : null,
      app.error ? h("p", { class: "err small", text: app.error }) : null,
      state.open.has(`perm:${app.id}`) ? permissionPrompt(app) : null,
      state.open.has(`set:${app.id}`) ? settingsForm(app) : null,
      h("div", { class: "row wrap" }, buttons),
      codeHolder,
      app.enabled && app.log.length ? h("details", { class: "small" }, h("summary", { class: "muted", text: "Registro" }), h("pre", { text: app.log.join("\n") })) : null,
    );
  }

  const sttEl = h("p", { class: "muted small" });
  const brokenEl = h("div", {});

  function render() {
    const d = state.data;
    if (!d) return;
    listEl.replaceChildren(...d.apps.map(appCard));
    brokenEl.replaceChildren(...d.broken.map((b) => h("p", { class: "err small", text: `Carpeta «${b.folder}» con errores: ${b.error}` })));
    sttEl.textContent = d.stt.available
      ? `Reconocimiento de voz local (Whisper): ${d.stt.models.map((m) => `${m.id} ${m.downloaded ? "✓ descargado" : "· sin descargar"}`).join(" · ")}`
      : "Reconocimiento de voz local no disponible en esta instalación (falta faster-whisper).";
  }

  async function load() {
    state.data = await api("/store");
    render();
  }

  // --- catálogo remoto -----------------------------------------------------------------------------
  const remoteEl = h("div", { class: "apps" });
  const remoteMsg = h("p", { class: "muted small", role: "status" });
  async function loadRemote(refresh = false) {
    remoteMsg.textContent = "Consultando el catálogo…";
    try {
      const { entries, error, url } = await api(`/store/catalog${refresh ? "?refresh=true" : ""}`);
      remoteMsg.textContent = error ? `No se pudo leer el catálogo (${error}). Origen: ${url}` : entries.length ? `Origen: ${url}` : "El catálogo está vacío.";
      const installedVersion = (id) => (state.data?.apps || []).find((a) => a.id === id)?.version || "";
      remoteEl.replaceChildren(...entries.map((e) => {
        const current = e.installed ? installedVersion(e.id) : "";
        const update = e.installed && e.version && current && current !== e.version;
        return h("article", { class: "app-card" },
          h("div", { class: "app-head" }, h("span", { class: "app-icon" }, glyph(e.icon)),
            h("div", { class: "what" }, h("strong", { text: e.name }), h("small", { text: ` ${e.version ? `v${e.version}` : ""}${e.author ? ` · ${e.author}` : ""}` }),
              e.community ? h("small", { class: "muted", text: " · comunidad" }) : null)),
          e.description ? h("p", { class: "muted small", text: e.description }) : null,
          e.community ? h("p", { class: "muted small", text: e.permissions.length ? `Pedirá: ${e.permissions.join(", ")}` : "No pide permisos." }) : null,
          h("div", { class: "row" }, h("button", { type: "button", text: update ? `Actualizar a v${e.version}` : e.installed ? "Reinstalar" : "Revisar e instalar", onclick: () => inspect(e.repo, e.subdir, e.sha256) })),
        );
      }));
    } catch (error) {
      remoteMsg.textContent = error.message;
    }
  }

  root.replaceChildren(
    h("article", { class: "card" },
      h("h2", { text: "Mis APPs" }),
      h("p", { class: "muted small", text: "Las APPs son pequeñas aplicaciones para el móvil que se ejecutan en este PC. Actívalas, añade su casilla al launcher y úsalas desde el móvil." }),
      listEl, brokenEl, sttEl, status,
    ),
    h("article", { class: "card" },
      h("h2", { text: "Instalar una APP" }),
      h("p", { class: "muted small", text: "Desde un repositorio de GitHub o un .zip. Antes de instalar verás sus permisos, los avisos del análisis del código y el código completo. Una APP es código que se ejecuta en tu PC: instala solo las de quien confíes." }),
      h("div", { class: "row" }, urlInput, h("button", { type: "button", text: "Revisar", onclick: () => urlInput.value.trim() && inspect(urlInput.value.trim()) }),
        h("button", { type: "button", class: "ghost", text: "Elegir .zip…", onclick: () => fileInput.click() }), fileInput),
      reviewBox,
    ),
    h("article", { class: "card" },
      h("h2", { text: "Catálogo" }),
      remoteMsg, remoteEl,
      h("div", { class: "row" }, h("button", { type: "button", class: "ghost", text: "Actualizar catálogo", onclick: () => loadRemote(true) })),
    ),
    h("article", { class: "card" },
      h("h2", { text: "Crear una APP con IA" }),
      h("p", { class: "muted small", text: "Describe lo que quieres y la IA (el modelo activo de la pestaña IA) escribe la APP. Solo puede usar lo que ofrece el SDK; tú revisas el código y decides si instalarla." }),
      prompt, h("div", { class: "row" }, generate),
    ),
    h("article", { class: "card" },
      h("h2", { text: "Para desarrolladores" }),
      h("p", { class: "small", text: "Escribir y publicar tus propias APPs es muy sencillo: un app.json y un main.py. La guía completa está en docs/APPS.md del repositorio (y en la carpeta del asistente). Cualquier APP instalada se puede exportar como .zip para compartirla o subirla a GitHub." }),
      h("p", { class: "small" }, "Para que aparezca en el catálogo de la comunidad, súbela en ", h("a", { href: "https://dash.pirueta.online/apps#publicar", target: "_blank", rel: "noopener", text: "dash.pirueta.online/apps" }), " con tu cuenta; una persona la revisa antes de publicarla."),
    ),
  );

  return {
    async show() {
      await load();
      if (!state.remote) { state.remote = true; loadRemote(); }
    },
  };
}

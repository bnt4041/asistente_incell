// Pestaña «IA»: modelos (nube y locales), claves de API y motor local (llama.cpp).
// Las claves solo viajan del navegador al servidor (nunca se muestran ni se devuelven).
import { h, api, icon } from "./common.js";

const MB = 1024 * 1024;
const fmtSize = (bytes) => (bytes >= 1024 * MB ? `${(bytes / 1024 / MB).toFixed(1)} GB` : `${Math.round(bytes / MB)} MB`);
const KEY_WHERE = { store: "guardada en el almacén de credenciales", env: "tomada de una variable de entorno" };

export function initLlm(root) {
  const state = { data: null, timer: null, busy: false };
  const msg = h("p", { class: "muted small", role: "status" });
  const say = (text, bad = false) => { msg.textContent = text; msg.className = bad ? "err small" : "muted small"; };

  async function call(path, body, method, done) {
    try {
      state.data = await api(path, body, method);
      render();
      if (done) say(done);
    } catch (error) {
      say(error.message, true);
    }
  }

  const providerName = (id) => state.data.providers.find((p) => p.id === id)?.name ?? id;

  // --- modelo activo ----------------------------------------------------------------------------
  const activeBox = h("div", {});
  function renderActive() {
    const d = state.data;
    const select = h("select", { "aria-label": "Modelo activo" },
      h("option", { value: "", text: `Automático: Claude (${d.default_model}) con la clave de Anthropic` }),
      d.models.map((m) => h("option", { value: m.id, text: `${m.label} · ${providerName(m.provider)}${m.ready ? "" : ` (${m.why.toLowerCase()})`}` })),
    );
    select.value = d.active ?? "";
    select.addEventListener("change", () => call("/llm/active", { id: select.value || null }, "PUT", "Modelo activo cambiado."));
    const result = h("span", { class: "muted small", role: "status" });
    const test = h("button", { type: "button", class: "ghost", text: "Probar", onclick: async () => {
      test.disabled = true;
      result.className = "muted small";
      result.textContent = "Preguntando… (un modelo local puede tardar al cargarse)";
      try {
        const r = await api("/llm/test", {}, "POST");
        result.className = r.ok ? "ok small with-icon" : "err small with-icon";
        result.replaceChildren(icon(r.ok ? "circle-check" : "circle-x"), r.ok ? `Responde: «${r.reply}» (${r.seconds} s)` : r.error);
      } catch (error) {
        result.className = "err small";
        result.textContent = error.message;
      }
      test.disabled = false;
    } });
    activeBox.replaceChildren(
      h("p", { class: "muted small", text: "El modelo que usan el Autoacople del launcher, la creación de APPs con IA y las APPs que piden «ai» (como el Traductor)." }),
      h("div", { class: "row" }, select, test), result,
    );
  }

  // --- lista de modelos y alta de modelos de la nube -----------------------------------------------
  const modelsBox = h("div", {});
  function renderModels() {
    const d = state.data;
    const rows = d.models.map((m) => h("div", { class: "model-row" },
      h("div", { class: "what" },
        h("strong", { text: m.label }), " ",
        h("span", { class: `badge ${m.ready ? "ok" : ""}`, text: m.ready ? "Listo" : m.why }), " ",
        d.active === m.id ? h("span", { class: "badge ok", text: "Activo" }) : null,
        h("div", { class: "muted small", text: `${providerName(m.provider)} · ${m.model}` }),
      ),
      h("div", { class: "row" },
        d.active === m.id ? null : h("button", { type: "button", text: "Usar", onclick: () => call("/llm/active", { id: m.id }, "PUT", `«${m.label}» es ahora el modelo activo.`) }),
        m.provider === "local" ? null : h("button", { type: "button", class: "ghost", text: "Quitar", onclick: () => call(`/llm/models/${encodeURIComponent(m.id).replace(/%2F/g, "/")}`, undefined, "DELETE") }),
      ),
    ));

    const cloud = d.providers.filter((p) => p.kind !== "local");
    const provider = h("select", { "aria-label": "Proveedor" }, cloud.map((p) => h("option", { value: p.id, text: p.name })));
    const model = h("input", { type: "text", class: "grow", placeholder: "modelo (p. ej. gpt-4o-mini)", autocomplete: "off", spellcheck: "false", "aria-label": "Nombre del modelo", list: "model-suggestions" });
    const label = h("input", { type: "text", placeholder: "nombre a mostrar (opcional)", "aria-label": "Nombre a mostrar" });
    const suggestions = h("datalist", { id: "model-suggestions" });
    const fillSuggestions = () => {
      const p = cloud.find((x) => x.id === provider.value);
      suggestions.replaceChildren(...p.suggested.map((s) => h("option", { value: s.model, text: s.label })));
      model.placeholder = p.suggested[0] ? `modelo (p. ej. ${p.suggested[0].model})` : "nombre del modelo en esa API";
    };
    provider.addEventListener("change", fillSuggestions);
    fillSuggestions();
    const add = () => model.value.trim() && call("/llm/models", { provider: provider.value, model: model.value.trim(), label: label.value.trim() }, "POST", "Modelo añadido. Si falta la clave, ponla más abajo.");
    model.addEventListener("keydown", (e) => e.key === "Enter" && add());

    modelsBox.replaceChildren(
      rows.length ? h("div", { class: "apps" }, rows) : h("p", { class: "muted small", text: "Aún no has añadido ningún modelo. Sin modelo activo se usa Claude con tu clave de Anthropic." }),
      h("h3", { class: "sub", text: "Añadir un modelo de la nube" }),
      h("div", { class: "row" }, provider, model, suggestions),
      h("div", { class: "row" }, label, h("button", { type: "button", text: "Añadir", onclick: add })),
    );
  }

  // --- claves de API --------------------------------------------------------------------------------
  const keysBox = h("div", { class: "apps" });
  function renderKeys() {
    keysBox.replaceChildren(...state.data.providers.filter((p) => p.kind !== "local").map((p) => {
      const input = h("input", { type: "password", class: "grow", autocomplete: "off", spellcheck: "false", placeholder: p.key_hint || "clave", "aria-label": `Clave de ${p.name}` });
      const save = () => input.value.trim() && call(`/llm/providers/${p.id}/key`, { api_key: input.value.trim() }, "PUT", `Clave de ${p.name} guardada.`);
      input.addEventListener("keydown", (e) => e.key === "Enter" && save());
      const url = p.custom_url ? h("input", { type: "url", class: "grow", value: p.base_url, placeholder: "https://api.ejemplo.com/v1  (o http://localhost:1234/v1)", "aria-label": "Dirección de la API" }) : null;
      return h("article", { class: "app-card" },
        h("div", { class: "app-head" },
          h("div", { class: "what" }, h("strong", { text: p.name }), " ",
            p.needs_key || p.key_configured
              ? h("span", { class: `badge ${p.key_configured ? "ok" : ""}`, text: p.key_configured ? `Clave ${KEY_WHERE[p.key_source] ?? "configurada"}` : "Sin clave" })
              : h("span", { class: "badge", text: "Clave opcional" })),
          p.docs ? h("a", { href: p.docs, target: "_blank", rel: "noopener noreferrer", class: "small with-icon" }, "Conseguir clave", icon("external-link", { size: "1em" })) : null,
        ),
        url ? h("div", { class: "row" }, url, h("button", { type: "button", text: "Guardar dirección", onclick: () => call("/llm/providers/custom/url", { base_url: url.value }, "PUT", "Dirección guardada.") })) : null,
        h("div", { class: "row" }, input, h("button", { type: "button", text: "Guardar clave", onclick: save }),
          p.key_source === "store" ? h("button", { type: "button", class: "ghost", text: "Quitar", onclick: () => call(`/llm/providers/${p.id}/key`, undefined, "DELETE") }) : null),
      );
    }));
  }

  // --- motor local ----------------------------------------------------------------------------------
  const localBox = h("div", {});
  function renderLocal() {
    const l = state.data.local;
    if (!l.available) { localBox.replaceChildren(h("p", { class: "muted small", text: l.reason })); return; }
    const job = l.job;
    const running = job?.state === "running";
    const parts = [];

    parts.push(h("p", { class: "muted small", text: "Ejecuta modelos de lenguaje en tu PC con llama.cpp: sin enviar nada a internet y sin clave. Hace falta descargar el motor una vez y, después, los modelos que quieras. Nada se descarga sin que lo pidas." }));

    if (!l.runtime.installed) {
      const variant = h("select", { "aria-label": "Variante del motor" }, l.runtime.options.map((o) => h("option", { value: o.id, text: `${o.label} · ${o.mb} MB` })));
      parts.push(h("div", { class: "row" }, variant,
        h("button", { type: "button", ...(running ? { disabled: "" } : {}), text: "Instalar el motor", onclick: () => {
          if (confirm(`Se descargará el motor llama.cpp (${l.runtime.tag}) desde GitHub, se comprobará su huella y se instalará en la carpeta de datos del asistente. ¿Continuar?`)) call("/llm/local/runtime", { variant: variant.value }, "POST");
        } })));
    } else {
      parts.push(h("p", { class: "small" }, h("span", { class: "badge ok", text: `Motor instalado (${l.runtime.installed === "vulkan" ? "GPU Vulkan" : "CPU"}, ${l.runtime.tag})` }),
        l.running ? h("span", { class: "badge ok", text: `Listo en memoria: ${l.running}` }) : null,
        l.loading ? h("span", { class: "badge", text: `Cargando ${l.loading}…` }) : null, " ",
        l.running ? h("button", { type: "button", class: "ghost", text: "Descargar de memoria", onclick: () => call("/llm/local/stop", {}, "POST", "Modelo descargado de la memoria.") }) : null,
        !l.running && !l.loading && l.models.length ? h("button", { type: "button", class: "ghost", text: "Cargar ahora", onclick: () => call("/llm/local/preload", {}, "POST", "Cargando el modelo en segundo plano…") }) : null));
      const keep = h("input", { type: "checkbox", ...(state.data.keep_ready ? { checked: "" } : {}), onchange: () => call("/llm/local/keep-ready", { enabled: keep.checked }, "PUT", keep.checked ? "La IA local se cargará al arrancar y quedará lista." : "La IA local se descargará tras 10 minutos sin uso.") });
      parts.push(h("label", { class: "switch-row small" }, keep, " Mantener la IA local lista: se carga al arrancar el asistente y se queda en memoria, así la primera pregunta no espera (ocupa RAM mientras tanto)."));
    }

    if (job) {
      const pct = job.total ? Math.round((job.done / job.total) * 100) : 0;
      parts.push(h("div", { class: "job" },
        h("div", { class: "small" }, h("strong", { text: job.name }), ` · ${job.phase}${job.state === "running" && job.total ? ` · ${fmtSize(job.done)} de ${fmtSize(job.total)} (${pct}%)` : ""}`),
        job.state === "running" ? h("progress", { max: job.total || 1, value: job.done }) : null,
        job.state === "error" ? h("p", { class: "err small", text: job.error }) : null,
        job.state === "running" ? h("button", { type: "button", class: "ghost", text: "Cancelar", onclick: () => call("/llm/local/cancel", {}, "POST") }) : null,
      ));
    }

    if (l.runtime.installed) {
      const have = new Map(l.models.map((m) => [m.file, m]));
      parts.push(h("h3", { class: "sub", text: "Modelos sugeridos" }));
      parts.push(h("div", { class: "apps" }, l.catalog.map((c) => h("article", { class: "app-card" },
        h("div", { class: "app-head" },
          h("div", { class: "what" }, h("strong", { text: c.label }), " ", h("span", { class: "badge", text: `${(c.size_mb / 1024).toFixed(1)} GB · RAM ${c.ram}` }), c.downloaded ? h("span", { class: "badge ok", text: "Descargado" }) : null,
            h("div", { class: "muted small", text: c.note })),
          c.downloaded
            ? h("button", { type: "button", class: "ghost", text: "Borrar", onclick: () => confirm(`¿Borrar «${c.label}» del disco?`) && call(`/llm/local/models/${encodeURIComponent(c.file)}`, undefined, "DELETE") })
            : h("button", { type: "button", ...(running ? { disabled: "" } : {}), text: "Descargar", onclick: () => confirm(`Se descargará «${c.label}» (${(c.size_mb / 1024).toFixed(1)} GB) desde Hugging Face y se comprobará su huella. ¿Continuar?`) && call("/llm/local/models", { catalog_id: c.id }, "POST") }),
        )))));

      const repo = h("input", { type: "text", class: "grow", placeholder: "usuario/repositorio-GGUF", autocomplete: "off", spellcheck: "false", "aria-label": "Repositorio de Hugging Face" });
      const file = h("input", { type: "text", class: "grow", placeholder: "modelo-Q4_K_M.gguf", autocomplete: "off", spellcheck: "false", "aria-label": "Fichero .gguf" });
      parts.push(h("h3", { class: "sub", text: "Descargar otro modelo (Hugging Face)" }));
      parts.push(h("div", { class: "row" }, repo, file, h("button", { type: "button", ...(running ? { disabled: "" } : {}), text: "Descargar", onclick: () => repo.value.trim() && file.value.trim() && confirm(`Se descargará ${file.value.trim()} desde huggingface.co/${repo.value.trim()}. ¿Continuar?`) && call("/llm/local/models", { repo: repo.value, file: file.value }, "POST") })));

      const extra = l.models.filter((m) => !l.catalog.some((c) => c.file === m.file));
      if (extra.length) parts.push(h("div", { class: "apps" }, extra.map((m) => h("div", { class: "model-row" },
        h("div", { class: "what" }, h("strong", { text: m.file }), h("div", { class: "muted small", text: fmtSize(m.size) })),
        h("button", { type: "button", class: "ghost", text: "Borrar", onclick: () => confirm(`¿Borrar «${m.file}» del disco?`) && call(`/llm/local/models/${encodeURIComponent(m.file)}`, undefined, "DELETE") })))));
      void have;
    }
    localBox.replaceChildren(...parts);
  }

  function render() {
    renderActive();
    renderModels();
    renderKeys();
    renderLocal();
    poll();
  }

  // Mientras hay una descarga se refresca cada segundo; al terminar se queda el resultado a la vista.
  function poll() {
    clearTimeout(state.timer);
    if (state.data?.local.job?.state !== "running" && !state.data?.local.loading) return;
    state.timer = setTimeout(async () => {
      try { state.data = await api("/llm"); render(); } catch { /* se reintenta */ }
    }, 1000);
  }

  root.replaceChildren(
    h("article", { class: "card" }, h("h2", { text: "Modelo activo" }), activeBox, msg),
    h("article", { class: "card" }, h("h2", { text: "Modelos" }), modelsBox),
    h("article", { class: "card" }, h("h2", { text: "Claves de API" }),
      h("p", { class: "muted small", text: "Las claves se guardan en el almacén de credenciales de Windows y nunca se muestran. Si prefieres variables de entorno: ANTHROPIC_API_KEY, OPENAI_API_KEY, DEEPSEEK_API_KEY." }), keysBox),
    h("article", { class: "card" }, h("h2", { text: "En este PC (llama.cpp)" }), localBox),
  );

  return {
    async show() {
      try { state.data = await api("/llm"); render(); } catch (error) { say(error.message, true); }
    },
    hide() { clearTimeout(state.timer); },
  };
}

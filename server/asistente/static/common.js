// Utilidades compartidas por el panel y la ventana del emulador.
// Todo el contenido dinámico se inserta con textContent (nunca innerHTML): los textos de los
// avisos pueden venir de nombres de carpeta o mensajes ajenos.

import { icon, glyph, hasIcon } from "./icons.js";

export { icon, glyph, hasIcon };
export const $ = (selector) => document.querySelector(selector);

export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key === "value") el.value = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value);
  }
  for (const child of children.flat()) if (child != null) el.append(child);
  return el;
}

/** Contenido de un botón: icono Lucide + texto (`name` vacío: solo el texto). Sirve como hijo de `h()`. */
export function label(name, text) {
  return h("span", { class: "with-icon" }, name ? glyph(name) : null, h("span", { text }));
}

/**
 * Icono de un atajo: su emoji, que se sustituye por el logo original (icono de la app del PC o
 * favicon de la web) en cuanto carga. Si no hay logo o falla, se queda el emoji.
 */
export function iconEl(sc, className) {
  const el = h("span", { class: className }, glyph(sc.icon || "app-window"));
  if (sc.logo && sc.id) {
    const img = new Image();
    img.className = "logo";
    img.alt = "";
    img.decoding = "async";
    img.draggable = false;
    img.addEventListener("load", () => el.replaceChildren(img), { once: true });
    img.src = `/admin/shortcuts/${encodeURIComponent(sc.id)}/icon?v=${encodeURIComponent(sc.logo)}`;
  }
  return el;
}

/** Llamada a `/admin`. Sin cuerpo y sin método es un GET; con cuerpo es POST salvo que se indique otro. */
export async function api(path, body, method) {
  const verb = method ?? (body === undefined ? "GET" : "POST");
  const options =
    verb === "GET"
      ? {}
      : {
          method: verb,
          headers: { "Content-Type": "application/json", "X-Asistente-Admin": "1" },
          ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        };
  const response = await fetch("/admin" + path, options);
  if (!response.ok) {
    let detail = "";
    try { detail = (await response.json()).detail; } catch { /* sin cuerpo JSON */ }
    throw new Error(typeof detail === "string" && detail ? detail : response.statusText);
  }
  return response.json();
}

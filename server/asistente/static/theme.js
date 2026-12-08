// Tema claro/oscuro. Se carga en <head> sin esperar, para que no haya destello al abrir la página.
// Preferencia guardada: "auto" (sigue al sistema), "light" o "dark".
(() => {
  const KEY = "asistente-theme";
  const media = window.matchMedia("(prefers-color-scheme: light)");
  const read = () => {
    try { return localStorage.getItem(KEY) || "auto"; } catch { return "auto"; }
  };
  const resolve = (pref) => (pref === "auto" ? (media.matches ? "light" : "dark") : pref);
  const apply = () => { document.documentElement.dataset.theme = resolve(read()); };

  apply();
  media.addEventListener("change", apply);
  // Cambios hechos en otra ventana (por ejemplo, el panel y el emulador abiertos a la vez).
  window.addEventListener("storage", (event) => { if (event.key === KEY) apply(); });

  window.asistenteTheme = {
    get: read,
    set(pref) {
      try { localStorage.setItem(KEY, pref); } catch { /* sin almacenamiento: solo esta sesión */ }
      apply();
    },
    cycle() {
      const next = { auto: "light", light: "dark", dark: "auto" }[read()];
      this.set(next);
      return next;
    },
  };
})();

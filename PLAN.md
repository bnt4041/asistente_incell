# Asistente IA en móvil Android — Plan

> Nombre provisional: `asistente_IA`. No usar "Claude" en el nombre final (marca de Anthropic; el proyecto es no oficial).

## 1. Objetivo

Convertir un Android (p. ej. Samsung A16) en un panel de asistente siempre encendido, conectado por Wi-Fi a tu PC:

- Avisos de Claude Desktop (tarea terminada, petición de permiso con botones Aceptar/Rechazar).
- Calendario (Outlook/Teams), rendimiento del equipo.
- Escuchar y traducir (voz).
- Widgets ampliables por plugins.

Proyecto **de código abierto**, para público **técnico**. Windows primero; después Linux de escritorio, ChromeOS y macOS.

## 2. Principios de diseño

1. **El móvil es un cliente ligero.** Micro, altavoz y pantalla. La IA pesada corre en el PC.
2. **Interfaz dirigida por el servidor.** El PC envía JSON con la descripción de cada widget; la app trae un conjunto pequeño de componentes y los dibuja. Un widget nuevo = un plugin Python, sin recompilar el APK.
3. **Protocolo versionado.** App y servidor negocian versión; un componente desconocido se pinta con un fallback genérico.
4. **Nada fijo en el código.** Sin IPs, sin rutas, sin dependencia de Outlook COM como única opción: todo detrás de interfaces.
5. **Privado por defecto.** Sin servidor central, sin cuentas, sin telemetría. Procesamiento local; las claves de API las aporta cada usuario.

## 3. Arquitectura

```
┌─ Android (app launcher) ───────────┐          ┌─ PC ─────────────────────────────┐
│ HomeActivity (Jetpack Compose)     │   WSS    │ Servidor (Python, FastAPI)       │
│  └ renderizador de widgets (JSON)  │◄────────►│  ├ bus de eventos                │
│ Servicio en primer plano           │   LAN    │  ├ plugins (1 por widget)        │
│  ├ WebSocket + mDNS                │          │  ├ hooks de Claude → eventos     │
│  ├ micro (+ palabra de activación) │          │  ├ STT / traducción / TTS (opt.) │
│  └ TTS para avisos                 │          │  └ proveedores de calendario     │
└────────────────────────────────────┘          └──────────────────────────────────┘
```

### Repo

```
asistente_IA/
  PLAN.md
  protocol/        especificación del protocolo (v1) y esquemas
  server/          servidor Python (paquete `asistente`)
  android/         app Kotlin + Compose (launcher)
  tools/           scripts de entorno de desarrollo
  docs/
```

## 4. Protocolo v1 (borrador)

Transporte: WebSocket (TLS con certificado autofirmado y huella fijada desde el QR de emparejamiento). Mensajes JSON; audio en tramas binarias (fase posterior).

Cliente → servidor
- `hello {protocol, token, features?, device:{name, model, app_version}}` — `features` declara capacidades opcionales (hoy `"layout"`, `"mic"` y `"screen"`)
- `action {id, widget, action, payload}` — p. ej. aceptar/rechazar un permiso, o `widget:"shortcuts", action:"run", payload:{id}` para ejecutar un atajo del PC (solo el id: el PC decide qué ejecutar)
- `audio.start` / `audio.stop` + tramas binarias PCM 16 kHz (fase 5)

Servidor → cliente
- `welcome {protocol, server_version, widgets:[{id, title, size}]}`
- `layout {layout:{columns, rows, pages:[{id, title, tiles:[{id, type:"widget"|"shortcut", ref, x, y, w, h}]}]}, shortcuts:[…]}` — diseño del launcher (con `landscape:{columns, rows, pages}`, derivado automáticamente del vertical con las mismas páginas; un cliente antiguo que no lo conozca usa el vertical); solo se envía a clientes que declararon `"layout"` (aditivo: no sube la versión del protocolo). `shortcuts` es la vista pública de los usados: de los del PC no incluye ruta, comando ni teclas
- `widget.state {widget, rev, ui}` — `ui` es un árbol de componentes
- `screen {clock:{enabled, idle_seconds, hour24, seconds}, notices:{glow, blur, speak, chime}, idle:[{id, app, icon, text, level}]}` — aspecto del móvil: reloj grande con fecha pequeña cuando está parado (`idle_seconds` sin tocarlo), borde que brilla en pulsos, fondo difuminado y timbre (`chime`: `off|bell|soft|alert`) en los avisos, y los iconos/avisos cortos que las APPs (permiso `idle`) ponen bajo el reloj; solo para clientes que declararon `"screen"`, se reenvía al cambiar (aditivo en v1)
- `notify {id, level, title, body, speak, actions:[{id,label}], expires_in}` — `speak` ya viene filtrado por el ajuste «Leer los avisos en voz alta»
- `notify.clear {id}`
- `ping` / `pong`

Componentes de UI v1: `card`, `text`, `stat`, `gauge`, `progress`, `list`, `button_row`. Cada nodo lleva `type` y propiedades; los hijos van en `children`.

## 5. Plugins (widgets)

Cada plugin es una carpeta/módulo con manifiesto (`id`, `version`, `permissions`) y una clase `Plugin` con `async def run(ctx)`, que publica `widget.state` y `notify` en el bus y recibe `action`. Los plugins de la distribución:

| Plugin | Fuente | Notas |
|---|---|---|
| `system_stats` | `psutil` + contadores de Windows | CPU, RAM, disco, red, batería, GPU; además la IA en uso (modelo activo, CPU/RAM de llama-server, llamadas de hoy) y Claude: tokens de las sesiones locales y, con la línea de estado, % y reinicio de los límites de 5 h y 7 días (`claude_usage.py`, `claude_statusline.py`) |
| `claude_events` | hooks de Claude Code | Pestaña Code de Claude Desktop |
| `claude_chat` | UI Automation / notificaciones (**experimental**) | Chat de Claude Desktop: requiere prueba previa |
| `calendar` | proveedores: Outlook COM → Graph → Google → ICS | Teams = citas del calendario |
| `translate` | faster-whisper + traducción local/Claude API | Módulo opcional descargable |

### Hooks de Claude

Un script sin dependencias (`claude_hook.py`, solo biblioteca estándar) recibe el evento por stdin y lo envía a `POST http://127.0.0.1:<puerto>/hooks/claude`. Para peticiones de permiso, el servidor mantiene la respuesta abierta hasta que el móvil responde o vence el tiempo, y devuelve la decisión al hook. El instalador añade los hooks a `~/.claude/settings.json` **fusionando** con los existentes, con consentimiento y de forma reversible.

> Verificado en la documentación de Claude Code (2026-12-08): formato `hooks` (evento → grupos → manejadores), eventos `Stop` y `Notification` (con `notification_type`; el aviso de permiso sale tras ~6 s si nadie responde), forma "exec" (`command` + `args`) sin shell, y que los hooks de varios ficheros se **fusionan**. En sesiones nuevas con carpeta no confiada, Claude retiene los hooks hasta aceptar la confianza del espacio de trabajo. **Sin documentar:** si la pestaña Code *local* de Claude Desktop los ejecuta (en sesiones SSH no se copian) y si el chat normal admite hooks (se asume que no).

## 6. Emparejamiento y seguridad

- El PC muestra un QR (dirección, puerto, token, huella del certificado). El móvil lo escanea una vez.
- TLS con huella fijada; token por dispositivo; revocable.
- Servidor escucha solo en la LAN; nunca expuesto a internet (remoto = Tailscale/VPN del usuario).
- Endpoint de hooks solo en `127.0.0.1`, con secreto local en el directorio de usuario.
- Claves de API en el almacén de credenciales del sistema.

## 7. Plataformas

| Orden | Plataforma | Notas |
|---|---|---|
| 1 | Windows | Instalador `.exe`, bandeja, arranque con el sistema, Outlook COM |
| 2 | Linux escritorio | Servicio systemd de usuario; solo hooks de Claude Code (**verificar** si hay Claude Desktop) |
| 3 | ChromeOS | Contenedor Linux (Crostini): NAT y mDNS limitados → emparejar por QR/IP |
| 4 | macOS | Claude Desktop existe; calendario vía EventKit/Graph |

Lo específico de cada SO (arranque automático, bandeja, calendario, contadores) va detrás de interfaces desde el primer día.

## 8. Despliegue

- **PC:** servidor empaquetado (PyInstaller) + instalador (Inno Setup); módulos pesados (Whisper, traducción) se descargan al activarlos. Comprobación de nuevas versiones en GitHub Releases.
- **Android:** APK firmado en GitHub Releases (sideload); Google Play y F-Droid más adelante. Comprobación de versión dentro de la app.
- **CI:** GitHub Actions que construye el instalador y el APK.
- **Modo dashboard:** además del launcher, la app funciona como app normal para quien no quiera cambiar su pantalla de inicio.

## 9. Riesgos

- **Chat de Claude Desktop sin hooks:** la lectura depende de detalles internos que pueden romperse con actualizaciones → función experimental, con prueba previa.
- **Licencias:** revisar palabra de activación (Porcupine y modelos preentrenados de openWakeWord no son libres para uso comercial). Whisper (MIT) y Argos Translate OK.
- **Audio de terceros:** implicaciones legales según el país → indicador visible de escucha y procesamiento local por defecto.
- **AMOLED:** quemado de pantalla → tema oscuro, desplazamiento de píxeles, atenuado/apagado por inactividad.
- **PC en suspensión:** el servidor se detiene; ajustar suspensión cuando esté enchufado.
- **Android 14:** el micro en segundo plano exige servicio con `foregroundServiceType="microphone"`; excluir la app de la optimización de batería de Samsung.

## 10. Hoja de ruta

1. **Servidor + protocolo:** `system_stats`, `claude_events`, cliente de consola para pruebas.
2. **App launcher mínima:** descubre el PC, empareja por QR, pinta widgets.
3. **Avisos con voz** y botones Aceptar/Rechazar.
4. **Prueba del chat de Claude Desktop** y calendario (Outlook COM).
5. **Micro:** pulsar para hablar, luego palabra de activación; transcripción y traducción.
6. **Empaquetado:** instalador, APK firmado, CI, documentación.

## 11. Estado (2026-12-08)

**Hecho**
- Servidor `server/` (Python 3.11, FastAPI): protocolo v1, hub, plugins `system_stats` y `claude_events` (activables/desactivables), endpoint local de hooks, cliente de consola (`python -m asistente.devclient`).
- Hook `asistente.claude_hook` (módulo con solo biblioteca estándar; ignora el proxy del sistema; tolera BOM; se ejecuta como `python -m asistente.claude_hook --config ...`).
- **Panel de control local** (`http://127.0.0.1:<puerto>/`, solo desde este equipo): estado, dispositivos conectados, instalar/quitar hooks de Claude, probar avisos, activar widgets, voz global, datos de conexión del móvil, actividad reciente y una **vista previa del móvil** que usa el mismo protocolo que la app (con voz del navegador). Sin dependencias ni compilación (HTML/CSS/JS).
- Seguridad del panel y de los hooks (`security.py`): solo loopback, validación de `Host` (anti DNS-rebinding), cabecera propia en las escrituras (anti-CSRF) y CSP estricta; el texto de los avisos se pinta siempre como texto.
- Instalador de hooks (`claude_settings.py`): fusiona sin pisar ajustes ajenos, forma "exec" sin shell, copia de seguridad con marca de hora, escritura atómica, no toca JSON ilegible.
- **Exe de Windows** (`tools\build-exe.ps1` → `dist\Asistente\Asistente.exe`, PyInstaller, sin consola): icono junto al reloj con menú (Abrir panel · Emulador del móvil · Vincular móvil / descargar APK · Iniciar con Windows · Salir), ventana propia (Edge/Chrome en modo `--app`), instancia única (un segundo arranque solo abre el panel), registro en `%LOCALAPPDATA%\asistente\asistente.log`, y el propio exe atiende los hooks de Claude (`--claude-hook`), sin necesitar Python. `-OneFile` genera un único exe (arranca más lento; por eso no es el modo por defecto).
- **Emulador del móvil**: el móvil simulado del panel, también en ventana aparte (`/emulator`). Habla el mismo protocolo que la app. No es un emulador Android real.
- **Descarga del APK + vinculación directa**: el panel genera un QR con un código temporal (10 min, 128 bits, límite de intentos fallidos). El móvil lo abre (`/pair/<código>`, accesible desde la LAN), descarga el APK (`/download/asistente.apk`) y pulsa «Abrir en la app» (`asistente://pair?host&port&token`); la app pide confirmación mostrando el destino. El APK se empaqueta dentro del exe (o se sustituye copiando `asistente.apk` a `%LOCALAPPDATA%\asistente\apk`).
- Arranque con Windows: clave `Run` del usuario, solo cuando la persona lo activa desde el menú.
- **Atajos** (`shortcuts.py`, `keys.py`, `apps.py`, plugin `shortcuts`): botones con destino **PC** (aplicación instalada o ruta, dirección web, combinación de teclas, comando) o **móvil** (app por paquete, dirección). Se crean, editan, prueban y borran en la pestaña **Atajos** del panel, que además ofrece un catálogo de ~60 predefinidos (Chrome, Edge, Firefox, Claude, Outlook, Teams, Office, Calculadora, VS Code, Spotify, webs, teclas multimedia/ventana/pestañas, apps Android habituales…) resueltos contra las aplicaciones realmente instaladas (`Get-StartApps`, con caché; las no encontradas salen apagadas). Hay un grabador de combinaciones de teclas. Las teclas se envían con `keybd_event`; las apps se lanzan con `os.startfile("shell:AppsFolder\\<AppID>")` (lanzar `explorer.exe shell:…` como proceso falla en silencio en este PC).
  - Seguridad: el móvil solo pide «ejecuta el atajo `<id>`»; qué se ejecuta lo decide lo guardado en el PC y nunca viaja al móvil. El plugin «Atajos desde el móvil» actúa de interruptor general (desactivado = el móvil no ejecuta nada), con freno de 10 ejecuciones cada 10 s. Quien tenga el token (red local, sin cifrar aún) puede lanzar los atajos ya definidos, incluidos los de tipo comando: otra razón para priorizar TLS.
- **Launcher con rejilla y páginas** (`layout.py`, pestaña **Launcher**): diseñador visual con rejilla de 2–8 columnas × 3–12 filas y hasta 8 páginas; se arrastran widgets y atajos desde la paleta, se mueven y se redimensionan (ratón, estirando la esquina, o teclado: flechas / Mayús+flechas / Supr), sin solapes ni salidas de la rejilla (el servidor lo vuelve a validar). Se guarda en `layout.json` y se envía en vivo a los móviles conectados. El emulador y la app muestran las páginas deslizables con puntos indicadores; los atajos del PC se ejecutan en el PC y los del móvil, en el móvil.
- **Vertical / horizontal automático:** solo se diseña el vertical. El horizontal se **deriva** de él (`layout.auto_landscape`): mismas páginas (mismos `id` y títulos), rejilla de celdas casi cuadradas (4×6 → 8×4) y cada casilla conserva su tamaño físico, de modo que dos widgets apilados pasan a ir lado a lado y los atajos de una celda rellenan los huecos. El servidor lo manda siempre en `layout.landscape` (protocolo sin cambios: la app y el emulador eligen según su orientación); un `landscape` guardado se ignora. En el diseñador, «Horizontal» es una vista previa de solo lectura (`POST /admin/layout/preview`). La vista previa girada del panel ocupa más ancho.
- **Widgets que se ajustan a su casilla:** el contenido se reduce (mínimo 0,55) hasta caber y crece un poco (máx. 1,35) si sobra sitio; si aun así no cabe, se desplaza (web) o se recorta (Android). Web: `zoom` + `ResizeObserver` en `phone.js`. Android: `Modifier.fitToBounds()` (`FitToBounds.kt`, bisección sobre medidas intrínsecas; si un componente no las admite, tamaño normal). Los atajos bajos muestran solo el icono.
- **Autoacople con IA** (botón «✨ Autoacoplar con IA» del diseñador, más «Ordenar sin IA» y «Deshacer»): `POST /admin/layout/arrange {layout, mode: ai|pack, hint}` devuelve una **propuesta** (no guarda nada; se revisa y se guarda como cualquier cambio). Con IA se llama a la API de Anthropic con la clave del propio usuario (`ai.py`; modelo `claude-haiku-5-5`, o `ASISTENTE_AI_MODEL`); solo viajan tipo, referencia, nombre y «pc/móvil» de cada elemento más los deseos escritos (nunca rutas, comandos ni teclas). `arrange.py` valida lo que devuelve: solo elementos que ya estaban, cada uno una vez, dentro de la rejilla y sin solapes; lo que falte se coloca en el primer hueco, así que la IA no puede inventar ni cambiar atajos. Sin IA (`pack`): widgets grandes primero y atajos rellenando, con páginas nuevas si hace falta. La clave (`PUT/DELETE /admin/ai`, nunca se devuelve) se guarda en el Administrador de credenciales de Windows (`secrets_store.py`, ctypes; fichero 0600 en otros sistemas) o se lee de `ANTHROPIC_API_KEY`.
- Los ficheros estáticos del panel se sirven con `Cache-Control: no-cache` (revalidan siempre): tras actualizar el exe no queda JS antiguo en el navegador.
- **Tema claro/oscuro/automático** en el panel, el emulador, la página de vinculación (sigue al sistema) y la app Android (ajuste propio: sistema/claro/oscuro; el oscuro usa negro puro por la pantalla AMOLED). Panel rediseñado (cabecera fija, interruptores, tarjetas) y **logo** nuevo (`static/logo.svg`: cuadrado redondeado violeta→azul con una rejilla 2×2 y un punto amarillo) usado en favicon, panel, página de vinculación, icono de la bandeja/exe (`tray.icon_image`) e icono adaptativo de Android.
- **Vincular desde la app (QR) y actualizar la app desde el PC** (APK 0.2.0):
  - **Conexión por nombre (0.5.3)**: `GET /api/pair/<código>` y el enlace `asistente://pair` añaden `name` (hostname) e `id` (`server_id`, aleatorio y estable en `config.json`). La app guarda `host` (última dirección que funcionó), `name` e `id`; al fallar, alterna `host` → `name` → `name.local` (`HostPlan`) y cada tres fallos busca por mDNS (`LanDiscovery`, `NsdManager`, servicio `Asistente-<id[:8]>`); el servidor lo anuncia con `zeroconf` (`discovery.Advertiser`, renueva la IP cada 20 s). La app que llega por otra dirección la guarda (`onHostFound`). Todos los campos nuevos son opcionales: los enlaces/QR antiguos siguen valiendo.
  - **Fuente nítida e iconos vectoriales (0.5.5)**: la fuente variable Manrope arrancaba en peso 200 y en el móvil real no se aplicaba el eje de peso (todo salía finísimo, la negrita no se notaba): ahora `res/font/` lleva Manrope estático en 5 pesos (400–800, generados con fontTools). Los atajos que no son apps usan iconos **Lucide** (154 en `gen-icons.py`; el catálogo ya los usa y el campo `icon` admite hasta 32 caracteres); los emojis antiguos se dibujan con su equivalente (`EmojiIcons`). La casilla reserva primero el hueco del nombre (1 línea si mide menos de 72 dp, 2 si no) y la insignia ocupa el resto (`tileBadgeSize`), porque en horizontal el nombre quedaba fuera de la casilla.
  - **Atajos y barras (0.5.4)**: cada atajo es una «pastilla» con degradado y borde del color del atajo; el icono va en una insignia redondeada (logo original sobre fondo claro, o icono/emoji blanco sobre degradado) y el nombre en negrita, hasta 2 líneas y reduciendo la letra (14→10 sp) antes de cortarlo. Los botones de Android (navegación) se ocultan siempre (`MainActivity.hideNavigationBar`; reaparecen al deslizar desde el borde) y el reposo ya no los devuelve al salir. Los textos de los widgets van en negrita.
  - **Aspecto del móvil (0.5.3)**: botón sol/luna en la barra para cambiar de tema (Automático/Claro/Oscuro sigue en Ajustes), tipografía +12 % (`TEXT_SCALE`), textos secundarios con más contraste, barra de estado de una línea y diálogo de conexión plegable.
  - «Ajustes → Escanear QR del PC» (lector ZXing propio, sin Google Play Services; pide la cámara solo entonces). Vale el mismo QR que muestra el panel (`http://<ip>:<puerto>/pair/<código>`): la app canjea el código en `GET /api/pair/<código>` (mismos límites de intentos y caducidad que la página) y recibe `{host, port, token}`; el host que usa es el del QR. También acepta un QR con el enlace `asistente://pair?…`. Siempre pide confirmar mostrando el destino.
  - `GET /api/app/version` (público en la LAN, como la descarga del APK) → `{available, version_code, version_name, sha256, size}`. La versión sale de `asistente.json`, que `tools/build-exe.ps1` escribe junto al APK (desde `output-metadata.json` + SHA-256); si el APK se sustituye a mano y no coincide con su ficha, la versión es desconocida y la app no ofrece actualizar. **Para ofrecer una versión nueva hay que subir `versionCode` en `android/app/build.gradle.kts`.**
  - La app comprueba al arrancar y al conectarse (máx. 1 vez/30 min) y tiene «Buscar actualizaciones» en Ajustes; si hay versión mayor, aparece «Actualizar» en la barra de estado. Descarga del PC (`/download/asistente.apk`) comprobando tamaño y SHA-256, y la entrega al instalador de Android (`FileProvider`, permiso «instalar apps desconocidas» la primera vez). Android exige la misma firma que la app instalada, así que un APK de otro origen no puede sustituirla. Con la firma de depuración la clave es la de la máquina que compila: compilar siempre en el mismo PC (o en publicación, con una clave de producción fija). La actualización cierra la app: hay que volver a abrirla.
- `ASISTENTE_DATA_DIR` sustituye la carpeta de datos (pruebas, instalación portátil).
- 356 tests de servidor (`pytest`) + 58 de la app (`gradlew testDebugUnitTest`). Prueba real del exe: panel, APK por la IP de la red idéntico al compilado, página de vinculación con enlace directo, hook vía exe y segunda instancia; el exe reconstruido (12:21) sirve el catálogo de atajos con apps reales y el panel nuevo. Desde el emulador se lanzó la Calculadora real con un atajo del PC.
- **Logos originales en los atajos (APK 0.2.3):** `server/asistente/icons.py`. Apps del PC: el icono del Shell de Windows (`IShellItemImageFactory`, por ctypes, vale para `.exe` y AppIDs de la Tienda/Office, 128 px, PNG propio sin Pillow). Webs `http(s)`: `<link rel=icon>` o `/favicon.ico` del propio dominio (se descartan enlaces a otros dominios; `.ico` con marcos PNG o BMP se convierte). Caché en `<datos>/icons/<huella>.png`; un fallo no se reintenta durante 10 min. `public_view` añade `logo` (huella; vacía si no aplica). Rutas: `GET /admin/shortcuts/{id}/icon` (panel/emulador, solo local) y `GET /api/shortcut-icon/{id}` (móvil, `Authorization: Bearer <token>`). Apps del móvil: la app usa `PackageManager.getApplicationIcon` (`ShortcutIcons.kt`, `IconLoader` con caché en memoria y en disco). Sin logo o con error, se queda el emoji. Verificado con los iconos reales de este PC (Chrome, Claude, Word, Spotify, Gmail, GitHub, YouTube) en el emulador; no visto en un móvil.
- **Sistema de APPs + Traductor (APK 0.3.0):** una APP es una carpeta con `app.json` + `main.py` (`class App(AppBase)`); se ejecuta **dentro del proceso del servidor (no es un sandbox)** y solo ve el objeto `ctx`. Guía: `docs/APPS.md`. Código en `server/asistente/appsys/`: `manifest.py` (validación de `app.json`, permisos `audio.pc/audio.mic/audio.phone/stt/ai/network/notify`), `lint.py` (análisis AST: módulos permitidos, funciones y atributos prohibidos; niveles *seguro* / *avanzado*), `package.py` (zip/GitHub/URL con límites y rutas seguras), `manager.py` (instalar en dos pasos —inspección con ficha de 15 min y luego instalación—, activar con permisos aceptados, ajustes, exportar, quitar; estado en `apps.json`), `runtime.py` (`ctx`: `set_ui`, `notify`, `spawn`, `settings`, `load_state/save_state`, `ai.complete`, `stt.transcribe`, `audio.utterances`, `http` con dominios declarados y límites por minuto; cada APP activa es un `Plugin` del hub con casilla en el launcher), `audio.py` (captura WASAPI loopback y micrófono con `soundcard`, VAD por energía → frases; `PhoneMic` para el micro del móvil), `stt.py` (faster-whisper CPU int8, modelos tiny/base/small descargados al usarlos), `catalog.py` (`index.json` remoto, por defecto el de este repositorio; `ASISTENTE_APPS_INDEX` lo cambia), `generator.py` (zona de IA generativa: la IA devuelve `app.json` + `main.py`, se valida y se analiza en modo estricto; nada se instala sin revisión), `routes.py` (API `/admin/store/...`; el nombre evita chocar con `/admin/apps`, la lista de aplicaciones de Windows de los atajos). Protocolo v1 aditivo: nodos `row` y `button` (acción del botón → `{"t":"action","widget","action","payload"}`), `text` con estilos `strong`/`big`, `tag` en elementos de lista, y audio del móvil por el WebSocket (marcos binarios PCM16 16 kHz mono; `{"t":"mic","on":…}` del servidor; `mic.state` del móvil; el cliente anuncia `"mic"` en `hello`). Panel: pestaña **APPs** (mis APPs, instalar por URL/zip con revisión, catálogo, «Crear con IA»). **Traductor** (`builtin_apps/translator/`): fuentes sonido del PC / micrófono del PC / micrófono del móvil activables con chips; Whisper local detecta el idioma; si ya es el idioma destino no se traduce; el resto va a Claude con las dos frases anteriores como contexto; muestra las últimas 6 líneas. Android: `MicStreamer`/`PcmFramer`, permiso `RECORD_AUDIO` en tiempo de ejecución con indicador rojo «Micrófono activo», `WidgetUi` con `row`/`button`. Ejemplo en `apps/cronometro/` y catálogo del repositorio en `apps/index.json` (con test que los valida). Empaquetado: extra `voice` (`numpy`, `soundcard`, `faster-whisper`); `build-exe.ps1` incluye `builtin_apps` y las bibliotecas de voz.
  - **Verificado:** pruebas automáticas (manifiesto, análisis, paquetes, audio/VAD con señales sintéticas, STT con doble, ciclo de vida real de APPs, rutas HTTP, catálogo, generador, Traductor de extremo a extremo con audio/STT/IA simulados); Whisper real y captura WASAPI real en este PC; la pestaña APPs en el panel (activar con permisos, añadir al launcher).
  - **No verificado:** la traducción real con Claude (sin clave en este equipo; modelo por defecto `claude-haiku-5-5`, o `ASISTENTE_AI_MODEL`); el micrófono del móvil en un dispositivo (permiso, indicador, flujo de audio); el aspecto en Android de `row`/`button` y la casilla del Traductor con `fitToBounds`; el catálogo remoto (el `apps/index.json` aún no está publicado en GitHub, por lo que el catálogo muestra un error 404 hasta subirlo); la calidad de lo que genera la IA; el rendimiento de Whisper en tiempo real con las tres fuentes a la vez.
- **Modelos de IA: nube + motor local (`server/asistente/llm/`, pestaña IA del panel):** `providers.py` (Anthropic, OpenAI, DeepSeek, «otro compatible con OpenAI» con dirección propia —https, o http solo a este equipo/red local— y el motor local), `registry.py` (`llm.json`: modelos añadidos, el activo y la dirección del proveedor «otro»; sin claves), `chat.py` (formato chat de OpenAI; `max_completion_tokens` para api.openai.com; quita `<think>`), `local.py` (llama.cpp gestionado), `routes.py` (`/admin/llm/...`, solo local + cabecera de administración). `AIService` elige el modelo activo (`complete`/`complete_with`); sin modelo elegido hace lo de siempre (Claude con la clave de Anthropic, ruta `/admin/ai` compatible). Claves por proveedor en el almacén de credenciales de Windows (`llm-key-<proveedor>`; Anthropic conserva `anthropic-api-key`) o variables `ANTHROPIC_API_KEY`/`OPENAI_API_KEY`/`DEEPSEEK_API_KEY`; nunca se devuelven. **Motor local:** el *runtime* (`llama-server.exe`, binarios oficiales de llama.cpp **b13077**, variantes CPU y Vulkan) se descarga bajo demanda de GitHub con versión y SHA-256 fijados en el código y se extrae sin salirse de su carpeta; los modelos GGUF vienen de Hugging Face y se verifican con la huella que publica (`X-Linked-ETag`), con reanudación y cancelación; catálogo de 6 modelos sugeridos (Qwen3 4B, Qwen2.5 1.5B/3B/7B, Llama 3.2 3B, Gemma 3 4B) y descarga de cualquier `.gguf` por repositorio+fichero. `llama-server` solo escucha en 127.0.0.1 con clave aleatoria, se apaga al cerrar el asistente. **IA local lista:** `llm.json` guarda `keep_ready` (por defecto activado): con él `AIService.warm_on_start()` precarga en segundo plano el modelo activo si es local (`LocalEngine.preload`, hilo `llm-preload`, no bloquea el arranque), el modelo no se descarga por inactividad y elegir un modelo local activo lo carga ya; sin él arranca al primer uso y se apaga a los 10 min sin uso. `POST /admin/llm/local/preload` («Cargar ahora»), `PUT /admin/llm/local/keep-ready`; `ctx.ai.warm(model)` para las APPs (el Traductor lo llama al pulsar Traducir). El estado local añade `loading` (fichero cargándose) y `running` solo cuenta cuando ya responde; `status()` no toma el cerrojo, así el panel no se cuelga durante la carga. Trabajos de descarga en hilos con progreso consultado por el panel (un trabajo a la vez). Datos en `<datos>/llm/{runtime,models,server.log}`.
  - **Verificado:** pruebas automáticas (proveedores, registro, formato OpenAI, enrutado, motor con red y proceso simulados, rutas, seguridad) y una **prueba real**: instalar el runtime CPU (huella verificada), descargar Qwen2.5 1.5B (1,1 GB, huella verificada), arrancar llama-server y traducir al español (2,7 s la primera vez por la carga, 0,4 s después); la pestaña IA en el panel (añadir modelo, listas, claves).
  - **No verificado:** las llamadas reales a OpenAI/DeepSeek/otros (no hay claves; el formato sigue sus documentaciones); la variante Vulkan en la GPU del PC; la calidad de los modelos pequeños en el Autoacople/creación de APPs (piden JSON estricto: un modelo de 1-4B puede fallar); el flujo de descarga desde los botones del panel (con sus diálogos de confirmación).
- **Tipografía, iconos y pantalla completa (APK 0.4.0):** fuente **Manrope** (OFL; woff2 variable en `static/fonts/`, TTF variable en `res/font/` de Android) y iconos **Lucide** (ISC). `tools/gen-icons.py` descarga de Lucide los iconos (84; ahora 90) de su lista y genera, a partir de los mismos datos, `static/icons.js` (`icon()`, `glyph()`, `hasIcon()`; SVG creados con DOM, nunca innerHTML) y `LucideData.kt` (trazados 24×24, trazo redondeado de 2 px, dibujados con `PathParser` en `Icons.kt`). Protocolo v1 aditivo: `button.icon`, `list item.tag`, `card.icon` y el `icon` del manifiesto aceptan un nombre Lucide o texto (emoji); si el nombre no se conoce se muestra literal. **`card.expandable`**: los clientes ofrecen un botón de pantalla completa (`maximize`) con la misma tarjeta, en vivo, más grande y con la pantalla encendida (web: capa sobre el móvil simulado + `requestFullscreen` + `wakeLock`; Android: diálogo a pantalla completa, texto ×1,5, `FLAG_KEEP_SCREEN_ON`). **Traductor:** ajuste nuevo `ai_model` (tipo de ajuste genérico: elige uno de los modelos de la pestaña IA; `ctx.ai.complete(..., model=id)`; vacío = el activo) y tarjeta `expandable`; sus chips e iconos usan Lucide.
- **Office y Teams (APP incluida `builtin_apps/office/`, servicios en `appsys/office.py`):** permisos nuevos `office` y `teams` y servicios `ctx.office` / `ctx.teams` (así la APP queda «segura»: sin `subprocess` ni `socket`). **Outlook clásico por COM** con PowerShell sin ventana (`-EncodedCommand`, `GetActiveObject`: nunca lanza Outlook; solo lectura: `UnReadItemCount` de la bandeja y calendario de hoy y mañana con `IncludeRecurrences`/`Restrict`; enlace de Teams sacado de lugar/cuerpo); `OfficeService.join` solo abre enlaces `teams.microsoft.com`/`teams.live.com` (`JOIN_RE`). **Teams (cliente nuevo):** `TeamsService` cliente WebSocket de la API local de terceros (`ws://127.0.0.1:8124`, protocolo 2.0.0, token en el almacén de credenciales `teams-api-token`, reconexión cada 5 s, abierto solo mientras una APP está suscrita; acciones en lista blanca). La APP: stats de correo y próxima reunión, agenda (4), aviso antes de cada reunión (una vez, guardado en el estado) y de correos nuevos, `set_idle` (correo, próxima reunión, micro), «Unirse», y botones de Teams en reunión. Iconos nuevos: `video video-off hand phone-off users briefcase` (90 en total). Pruebas con servidor WebSocket de mentira y Outlook simulado (`tests/test_apps_office.py`).
  - **Teams sin API (`appsys/winteams.py`, APP 1.1.0, permiso `teams.chat`):** en la organización del usuario TI no deja activar la API (el apartado no existe en Privacidad). `TeamsNotices` lee en solo lectura `%LOCALAPPDATA%MicrosoftWindowsNotificationswpndatabase.db` (tablas `Notification`/`NotificationHandler`; solo manejadores `MSTeams_8wekyb3d8bbwe!…`): toasts nuevos (`Order` mayor que el último; la primera lectura fija la línea base) → remitente/texto, `scenario="incomingCall"` → llamada, y el `badge` como contador de no leídos. `TeamsKeys` pone en primer plano la ventana de Teams (preferida la de «reunión/meeting/llamada»; truco de Alt para `SetForegroundWindow`), comprueba que el primer plano es de `ms-teams.exe` y manda Ctrl+Mayús+M/O/K/H (documentados por Microsoft; que funcionen fuera de foco no está documentado, por eso se enfoca), y devuelve el primer plano anterior. `TeamsService.act` usa la API si hay conexión y, si no, las teclas.
  - **Verificado:** pruebas automáticas; el script real de PowerShell con Outlook cerrado («cerrado», 0,7 s) y con Outlook abierto (correos sin leer y 10 reuniones de hoy y mañana con enlaces de Teams, 0,6 s; `Restrict` con fechas en formato regional correcto).
  - **No verificado:** avisos de Teams con toasts reales (la lectura de la base se probó con el estado real: contador 0, y con una base simulada), teclas sobre una reunión real; el protocolo de la API de Teams contra un Teams real: Microsoft solo documenta cómo activarla y emparejar (Ajustes → Privacidad), no el protocolo; los mensajes se basan en la API 2.0.0 conocida por proyectos de terceros y el parseo es tolerante. En este PC Teams está abierto pero con la API desactivada (puerto 8124 cerrado).
  - **Verificado:** tests (386), el panel con Manrope e iconos, la pantalla completa del Traductor en el móvil simulado, y que la app Android compila con 66 tests. **No verificado:** Manrope e iconos en un móvil real; el diálogo de pantalla completa en Android (insets, actualización en vivo, pantalla encendida); `requestFullscreen` a pantalla del PC (el navegador integrado de la herramienta no lo concede; depende del navegador/ventana del emulador).
- JDK 17 en `%LOCALAPPDATA%\Programs\jdk-17`.

- SDK de Android instalado (`tools/setup-android-sdk.ps1`, `tools/env.ps1`).
- App `android/` (Kotlin + Compose, launcher + modo dashboard): cliente WebSocket con reconexión, renderizador de widgets, avisos con botones y voz (TTS), ajustes manuales. **El APK debug compila** (`gradlew assembleDebug`); aún sin probar en un dispositivo.

**Pendiente inmediato**
- Instalar el APK en el A16 por Wi-Fi (depuración inalámbrica) y probar contra el servidor.
- La app mantiene la conexión en la actividad; un servicio en primer plano llega con el micro.
- Dev: el WebSocket va **sin TLS** todavía; TLS + emparejamiento por QR es el siguiente bloque de seguridad.
- Probar los hooks reales: pulsar "Instalar hooks" en el panel (el panel nunca lo hace solo) y abrir una sesión **nueva** en la pestaña Code de Claude Desktop. La documentación no confirma que la pestaña Code local lea `~/.claude/settings.json`: hay que comprobarlo.
- Aprobación desde el móvil de permisos de Claude: la documentación describe `PermissionRequest` con salida `{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"allow"|"deny"}}}` (el código de salida 2 no cuenta como decisión; el timeout por defecto es 600 s). **No documentado:** qué ocurre si el hook vence sin decisión → probarlo antes de implementar. `Hub.ask()` ya está listo y probado.
- **No verificado visualmente:** el icono y el menú de la bandeja (el proceso arranca y sigue vivo sin errores en el registro) y que Windows pida permiso de firewall la primera vez.
- **No probado en un móvil:** el flujo QR → descarga → «Abrir en la app» → diálogo de confirmación. Servidor verificado simulando al móvil por la IP de la red; app verificada por compilación y tests del validador. El QR no se ha escaneado con una cámara.
- El token de la vinculación viaja por HTTP en la LAN (código temporal + límite de intentos). TLS + huella fijada lo sustituirá.
- APK con firma de depuración: para publicar hace falta firma de producción (y probablemente Play Protect avise al instalar).
- Posible fallo de reconexión del panel visto en una terminal (decenas de conexiones nuevas sin cierre); no se reproduce con el código actual (43 s estable). El servidor ahora registra el navegador de cada cliente (`agent`) para diagnosticarlo si reaparece.
- **No verificado:** la llamada real a la API de Anthropic (no hay clave en este equipo: probado con respuestas simuladas y comprobando que un modelo/clave erróneos dan mensajes claros; si el modelo por defecto no existe para tu clave, usa `ASISTENTE_AI_MODEL`). En el móvil, el ajuste de widgets a su casilla y la instalación de la 0.2.2.
- **No verificado en el móvil:** el lector de QR con la cámara real y el flujo de actualización (descarga + instalador + permiso); el servidor sí está probado de extremo a extremo con el exe (versión, descarga con la misma huella, canje del código, 404 con código falso). El APK 0.1.0 ya instalado no trae el actualizador: hay que instalar la 0.2.0 a mano una vez.
- **No verificado:** el tema (claro/oscuro), la orientación horizontal y el nuevo aspecto de la app Android (compilan y el parser pasa sus tests, pero no se han visto en pantalla); la rejilla paginada y los atajos de la app Android (compila y el parser/validadores pasan sus tests, pero no se ha visto en pantalla ni en un dispositivo); el envío real de combinaciones de teclas (solo se probó con una tecla inocua, F15, y con un doble de prueba); arrastrar desde la paleta a la rejilla con el ratón (HTML5 drag-and-drop; sí se probó clic para añadir, estirar con el ratón y el teclado).
- Atajos: ordenar atajos por categorías dentro del launcher, carpetas de atajos y «lanzar si no está abierto / enfocar si ya lo está».
- Emulador Android real (AVD) integrado: decisión pendiente (descarga de imágenes de sistema de varios GB; requiere virtualización activa).
- Revocar/regenerar el token cerrando las sesiones abiertas; QR de emparejamiento.
- Medidor de GPU (Intel Arc) vía contadores de Windows; no hay `nvidia-smi`.

## 12. Decisiones abiertas

- Licencia (recomendación: Apache-2.0, por la cláusula de patentes).
- Nombre definitivo.
- Idiomas de traducción objetivo y si se ofrece modo online (API de Claude) además del local.

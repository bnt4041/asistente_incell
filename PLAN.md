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
- `hello {protocol, token, features?, device:{name, model, app_version}}` — `features` declara capacidades opcionales (hoy `"layout"`)
- `action {id, widget, action, payload}` — p. ej. aceptar/rechazar un permiso, o `widget:"shortcuts", action:"run", payload:{id}` para ejecutar un atajo del PC (solo el id: el PC decide qué ejecutar)
- `audio.start` / `audio.stop` + tramas binarias PCM 16 kHz (fase 5)

Servidor → cliente
- `welcome {protocol, server_version, widgets:[{id, title, size}]}`
- `layout {layout:{columns, rows, pages:[{id, title, tiles:[{id, type:"widget"|"shortcut", ref, x, y, w, h}]}]}, shortcuts:[…]}` — diseño del launcher (con `landscape:{columns, rows, pages}`, derivado automáticamente del vertical con las mismas páginas; un cliente antiguo que no lo conozca usa el vertical); solo se envía a clientes que declararon `"layout"` (aditivo: no sube la versión del protocolo). `shortcuts` es la vista pública de los usados: de los del PC no incluye ruta, comando ni teclas
- `widget.state {widget, rev, ui}` — `ui` es un árbol de componentes
- `notify {id, level, title, body, speak, actions:[{id,label}], expires_in}`
- `notify.clear {id}`
- `ping` / `pong`

Componentes de UI v1: `card`, `text`, `stat`, `gauge`, `progress`, `list`, `button_row`. Cada nodo lleva `type` y propiedades; los hijos van en `children`.

## 5. Plugins (widgets)

Cada plugin es una carpeta/módulo con manifiesto (`id`, `version`, `permissions`) y una clase `Plugin` con `async def run(ctx)`, que publica `widget.state` y `notify` en el bus y recibe `action`. Los plugins de la distribución:

| Plugin | Fuente | Notas |
|---|---|---|
| `system_stats` | `psutil` + contadores de Windows | CPU, RAM, disco, red, batería, GPU |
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
  - «Ajustes → Escanear QR del PC» (lector ZXing propio, sin Google Play Services; pide la cámara solo entonces). Vale el mismo QR que muestra el panel (`http://<ip>:<puerto>/pair/<código>`): la app canjea el código en `GET /api/pair/<código>` (mismos límites de intentos y caducidad que la página) y recibe `{host, port, token}`; el host que usa es el del QR. También acepta un QR con el enlace `asistente://pair?…`. Siempre pide confirmar mostrando el destino.
  - `GET /api/app/version` (público en la LAN, como la descarga del APK) → `{available, version_code, version_name, sha256, size}`. La versión sale de `asistente.json`, que `tools/build-exe.ps1` escribe junto al APK (desde `output-metadata.json` + SHA-256); si el APK se sustituye a mano y no coincide con su ficha, la versión es desconocida y la app no ofrece actualizar. **Para ofrecer una versión nueva hay que subir `versionCode` en `android/app/build.gradle.kts`.**
  - La app comprueba al arrancar y al conectarse (máx. 1 vez/30 min) y tiene «Buscar actualizaciones» en Ajustes; si hay versión mayor, aparece «Actualizar» en la barra de estado. Descarga del PC (`/download/asistente.apk`) comprobando tamaño y SHA-256, y la entrega al instalador de Android (`FileProvider`, permiso «instalar apps desconocidas» la primera vez). Android exige la misma firma que la app instalada, así que un APK de otro origen no puede sustituirla. Con la firma de depuración la clave es la de la máquina que compila: compilar siempre en el mismo PC (o en publicación, con una clave de producción fija). La actualización cierra la app: hay que volver a abrirla.
- `ASISTENTE_DATA_DIR` sustituye la carpeta de datos (pruebas, instalación portátil).
- 171 tests de servidor (`pytest`) + 36 de la app (`gradlew testDebugUnitTest`). Prueba real del exe: panel, APK por la IP de la red idéntico al compilado, página de vinculación con enlace directo, hook vía exe y segunda instancia; el exe reconstruido (12:21) sirve el catálogo de atajos con apps reales y el panel nuevo. Desde el emulador se lanzó la Calculadora real con un atajo del PC.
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
- Atajos: faltan iconos propios (hoy emoji), ordenar atajos por categorías dentro del launcher, carpetas de atajos y «lanzar si no está abierto / enfocar si ya lo está».
- Emulador Android real (AVD) integrado: decisión pendiente (descarga de imágenes de sistema de varios GB; requiere virtualización activa).
- Revocar/regenerar el token cerrando las sesiones abiertas; QR de emparejamiento.
- Medidor de GPU (Intel Arc) vía contadores de Windows; no hay `nvidia-smi`.

## 12. Decisiones abiertas

- Licencia (recomendación: Apache-2.0, por la cláusula de patentes).
- Nombre definitivo.
- Idiomas de traducción objetivo y si se ofrece modo online (API de Claude) además del local.

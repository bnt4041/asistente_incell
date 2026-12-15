# Guía para crear APPs

Una **APP** es una pequeña aplicación para el móvil que se ejecuta en el PC. Aparece como una casilla
(widget) del launcher del móvil, con su interfaz y sus botones, y puede escuchar el sonido del PC, usar
el micrófono, hablar con la IA, avisar al móvil… todo ello declarado en un manifiesto que la persona
acepta al activarla.

El asistente trae de serie el **Traductor** y **Office y Teams** (ver el [apéndice](#apéndice-office-y-teams)), tiene un **catálogo** (pestaña *APPs* del panel) y deja
instalar APPs desde un repositorio de GitHub, una URL `.zip` o un fichero. También puede **crearlas con
IA** a partir de una descripción.

- [Una APP en 2 minutos](#una-app-en-2-minutos)
- [El manifiesto `app.json`](#el-manifiesto-appjson)
- [La clase `App` y el contexto `ctx`](#la-clase-app-y-el-contexto-ctx)
- [Interfaz: los componentes](#interfaz-los-componentes)
- [Permisos](#permisos)
- [Ajustes](#ajustes)
- [Qué puede importar tu código (y por qué)](#qué-puede-importar-tu-código-y-por-qué)
- [Publicar y compartir](#publicar-y-compartir)
- [Crear APPs con IA](#crear-apps-con-ia)
- [Probar sin móvil](#probar-sin-móvil)
- [Seguridad: qué garantiza y qué no](#seguridad-qué-garantiza-y-qué-no)

## Una APP en 2 minutos

Una carpeta con dos ficheros:

```
mi-app/
├── app.json     ← quién es y qué permisos pide
└── main.py      ← lo que hace
```

`app.json`:

```json
{
  "id": "saludo",
  "name": "Saludo",
  "version": "1.0.0",
  "icon": "👋",
  "size": "s",
  "description": "Un botón que avisa al móvil.",
  "permissions": ["notify"]
}
```

`main.py`:

```python
from asistente.appkit import AppBase, button, card, text

class App(AppBase):
    async def on_start(self, ctx):
        await ctx.set_ui(card("Saludo", text("¡Funciona!"), button("Pulsa", "hola", style="primary")))

    async def on_action(self, ctx, action, payload):
        if action == "hola":
            await ctx.notify("Hola", "Me has pulsado")
```

Para probarla: pestaña **APPs** → *Elegir .zip…* (comprime la carpeta) o sube la carpeta a GitHub y pega
la dirección en *Instalar una APP*. Revisarás permisos y código, la instalas, la activas y pulsas
*Añadir al launcher*. Un ejemplo algo más completo (botones, tarea de fondo, estado guardado, ajustes) está
en [`apps/cronometro/`](../apps/cronometro).

## El manifiesto `app.json`

| Campo | Obligatorio | Descripción |
|---|---|---|
| `id` | sí | De 3 a 30 caracteres: minúsculas, números, `-` o `_`, empezando por letra. Identifica la APP; no cambies el `id` entre versiones. |
| `name` | sí | Nombre visible (máx. 40). |
| `version` | sí | Tipo `1.0.0`. Si publicas una versión nueva, sube el número. |
| `api` | no | Versión de la API del asistente (ahora `1`). |
| `description` | no | Qué hace (máx. 400). Sé honesto sobre los datos que usa: se muestra antes de instalar. |
| `author` | no | Autoría (máx. 60). |
| `icon` | no | Un [icono](#iconos) (nombre de Lucide, p. ej. `timer`) o un emoji (máx. 30 caracteres). |
| `size` | no | Tamaño inicial en el launcher: `s` (4×2), `m` (4×3, por defecto) o `l` (4×4). La persona puede cambiarlo. |
| `entry` | no | Fichero de entrada (por defecto `main.py`). |
| `permissions` | no | Lista de [permisos](#permisos). |
| `network` | si usas `network` | Dominios `https` a los que puedes llamar (máx. 10). |
| `settings` | no | [Ajustes](#ajustes) configurables desde el panel (máx. 20). |
| `homepage` | no | Dirección web del proyecto. |

Cualquier error en el manifiesto se explica al revisar la APP antes de instalarla.

## La clase `App` y el contexto `ctx`

Tu fichero de entrada define `class App(AppBase)`. Todos los métodos son opcionales y `async`:

| Método | Cuándo se llama |
|---|---|
| `on_start(ctx)` | Al activar la APP, o al arrancar el asistente si ya estaba activa. Pinta la interfaz inicial y lanza tareas. |
| `on_action(ctx, action, payload)` | La persona pulsó un `button` tuyo. `action` y `payload` son los que le diste al botón. |
| `on_settings(ctx)` | Se cambió un ajuste desde el panel. Los valores nuevos están en `ctx.settings`. |
| `on_stop(ctx)` | Al desactivar la APP o cerrar el asistente (hasta 5 s). Libera lo que hayas abierto. |

Si cualquiera de ellos lanza una excepción, la APP **no tumba el servidor**: su casilla muestra el error y
el detalle queda en el registro (*Ver código* y el panel de la APP).

### `ctx` (lo único que necesitas)

| | |
|---|---|
| `ctx.id`, `ctx.manifest` | Identificador y manifiesto de la APP. |
| `await ctx.set_ui(nodo)` | Pinta la interfaz de tu casilla. Llámala cada vez que cambie algo. |
| `ctx.settings` | `dict` con los ajustes actuales (con sus valores por defecto ya aplicados). |
| `ctx.load_state()` / `ctx.save_state(dict)` | Datos propios que sobreviven a reinicios (JSON pequeño). |
| `ctx.spawn(corutina, name="")` | Lanza una tarea de fondo. Se cancela sola al desactivar la APP y sus errores se anotan. **Usa esto en vez de `asyncio.create_task`.** |
| `ctx.log(mensaje)` | Anota una línea en el registro de la APP (últimas 100). |
| `await ctx.notify(titulo, cuerpo="", level="info", speak=False)` | Aviso al móvil. Permiso `notify`. `level`: `info`, `success`, `warning`, `error`, `attention`. |
| `await ctx.set_idle([{"icon": "mail", "text": "3", "level": "info"}])` | Iconos y textos cortos (máx. 40 caracteres, 6 por APP) bajo el reloj que el móvil muestra en reposo; `[]` los quita. Permiso `idle`. Se quitan solos al desactivar la APP. |
| `await ctx.ai.complete(system, user, max_tokens=1024, model="")` | Pide una respuesta de texto a la IA: el modelo activo de la pestaña *IA* (nube con su clave, o un modelo local), o el que indiques en `model` (id, normalmente de un ajuste `ai_model`); tu APP no necesita saber cuál. Permiso `ai`. Límite: 40 llamadas/minuto. Los modelos locales pequeños siguen peor las instrucciones largas o el formato estricto: pide respuestas cortas y tolera fallos. |
| `await ctx.ai.warm(model="")` | Pide cargar ya el modelo local (si lo es) para que la primera `complete` no espere; no bloquea ni falla (devuelve `False` si no hace falta). Llámalo cuando la persona va a usar la IA (p. ej. al pulsar «Empezar»). Permiso `ai`. |
| `ctx.audio.utterances(fuente, device="")` | Iterador asíncrono de frases de voz: `fuente` es `"pc"` (sonido del PC), `"mic"` (micrófono del PC) o `"phone"` (micrófono del móvil). Cada `Utterance` trae `pcm` (PCM16, 16 kHz, mono), `seconds`, `source` y `ended_at`. Permisos `audio.pc` / `audio.mic` / `audio.phone`. |
| `await ctx.audio.devices()` | Dispositivos de audio del PC. |
| `ctx.audio.phone_available()` | `True` si hay un móvil conectado con soporte de micrófono. |
| `await ctx.stt.transcribe(pcm, model="base", language=None)` | Voz a texto con Whisper en el PC. Devuelve `SttResult(text, language, probability)`. Permiso `stt`. La primera vez descarga el modelo (`tiny` ≈ 75 MB, `base` ≈ 145 MB, `small` ≈ 480 MB). |
| `await ctx.stt.prepare(model)` / `ctx.stt.status()` | Descarga el modelo por adelantado / estado de los modelos. |
| `await ctx.office.snapshot()` | Lee del **Outlook de escritorio** (el clásico, abierto; no se abre solo) `{"running", "unread", "events": [{subject, start, end, location, all_day, busy, url}], "error"}`: correos sin leer de la bandeja de entrada y reuniones de hoy y mañana (horas ISO locales; `url` es el enlace de Teams si lo hay). Solo lectura. Permiso `office`. Límite: 12 llamadas/minuto. |
| `await ctx.office.join(url)` | Abre en el PC un enlace de reunión de Teams (solo `teams.microsoft.com` / `teams.live.com`, nada más). Devuelve `False` si no lo es. Permiso `office`. |
| `ctx.teams.state()` / `async for estado in ctx.teams.updates()` | Estado de la reunión de Teams (API local del cliente nuevo): `connected`, `paired`, `in_meeting`, `muted`, `camera`, `hand`, `sharing`, `recording`, `blurred`, `unread`, `can`. `updates()` entrega el estado cada vez que cambia y mantiene abierta la conexión mientras lo uses. Permiso `teams`. |
| `await ctx.teams.act(accion)` | `"toggle-mute"`, `"toggle-video"`, `"toggle-hand"`, `"toggle-blur"` o `"leave-call"`. Por la API de Teams si está conectada; si no, **manda a Teams su atajo de teclado** (Ctrl+Mayús+M/O/K/H; sin `toggle-blur`) poniendo su ventana delante, y solo si Teams queda en primer plano. `False` si no se pudo (Teams cerrado…). Permiso `teams`. |
| `await ctx.teams.notices()` | Avisos nuevos de Teams desde la última llamada, leídos de la base de avisos de Windows (solo los de Teams): `{"available", "unread", "new": [{title, text, call}]}`; `unread` es el contador del icono de Teams. La primera llamada solo fija el punto de partida. Permiso `teams.chat`. |
| `await ctx.http.get_text(url)` / `get_json(url)` | Descarga de los dominios declarados en `network` (solo `https`, máx. 1 MB, 30 llamadas/minuto, sin saltar a otros dominios). Permiso `network`. |

Un permiso que no pediste (o que la persona no concedió) lanza `PermissionDenied`.

### Un patrón típico: escuchar en segundo plano

```python
class App(AppBase):
    async def on_start(self, ctx):
        self.lines = []
        ctx.spawn(self.listen(ctx), name="listen")

    async def listen(self, ctx):
        async for utt in ctx.audio.utterances("mic"):
            result = await ctx.stt.transcribe(utt.pcm, model=ctx.settings["model"])
            self.lines.insert(0, result.text)
            await ctx.set_ui(card("Lo que oigo", item_list([{"title": t} for t in self.lines[:6]])))
```

## Interfaz: los componentes

La interfaz es un árbol de nodos que construyes con funciones de `asistente.appkit`. Se dibuja igual en el
móvil que en el emulador del panel, con el tema del launcher. No hay HTML ni código en el móvil: **solo
datos**, por eso una APP no puede romper la pantalla del teléfono.

| Función | Qué dibuja |
|---|---|
| `card(titulo, *hijos, icon="", expandable=False)` | Contenedor con título (puede ser `None`) e [icono](#iconos) opcional. Todas las APPs devuelven una `card` en la raíz. Con `expandable=True` el móvil y el emulador ofrecen un botón de **pantalla completa** que muestra la misma tarjeta, en vivo y más grande, con la pantalla encendida (útil para leer de lejos, como en el Traductor). |
| `text(valor, style="body")` | Texto. `style`: `body`, `muted`, `strong`, `big`. |
| `stat(etiqueta, valor, unit="")` | Dato destacado, p. ej. `stat("Tiempo", "00:12")`. |
| `gauge(etiqueta, valor, max=100, unit="%")` | Indicador circular. |
| `progress(etiqueta, valor, max=100)` | Barra de progreso. |
| `item_list([{"title", "subtitle", "tag"}])` | Lista; `subtitle` y `tag` (un [icono](#iconos) o texto corto) son opcionales. |
| `row(*hijos)` | Hijos en horizontal con el mismo ancho (botones en fila, por ejemplo). |
| `button(etiqueta, action, payload=None, style="ghost", selected=False, icon="")` | Botón. Al pulsarlo se llama a `on_action(ctx, action, payload)`. `icon`: un [icono](#iconos) junto a la etiqueta. `style`: `ghost`, `primary`, `danger`. `selected=True` lo resalta (útil para «chips»). |

### Iconos

Donde un componente admite `icon` (o `tag`, o el `icon` del manifiesto) puedes poner un **nombre de icono
[Lucide](https://lucide.dev/icons/)** de los incluidos, o un emoji/símbolo. Si el nombre no es uno de los
incluidos, el texto se muestra tal cual. Se dibujan con el color del tema, igual en el PC y en el móvil.

Incluidos (90; `video video-off hand phone-off users briefcase` al final): `languages volume-2 mic mic-off smartphone play pause square maximize minimize trash-2 sparkles x check
triangle-alert plus settings chevron-left chevron-right external-link sun moon sun-moon monitor undo-2 rotate-ccw
refresh-cw layout-grid app-window puzzle timer brain cloud cpu key-round download upload copy bell globe zap send
circle-check circle-x eye eye-off pencil save search house calculator folder mail message-square music camera wifi
clock calendar link qr-code power info circle-help keyboard terminal store package file-code shield-check bot server
hard-drive volume-x subtitles captions arrow-left arrow-right chevrons-up-down grip scan-line type`.
La lista sale de `tools/gen-icons.py`: para añadir más, ponlos ahí y ejecútalo (regenera el módulo web y el de Android).

Consejos: la casilla es pequeña. Muestra lo esencial, limita las listas (5-6 elementos) y usa botones
para lo demás. Si repintas cada segundo, hazlo solo mientras algo cambia.

## Permisos

Se declaran en `permissions` y la persona los acepta al activar la APP (se le muestran con texto claro).
Cambiar los permisos en una versión nueva obliga a aceptarlos otra vez.

| Permiso | Qué permite | Se le explica así |
|---|---|---|
| `audio.pc` | `ctx.audio` con la fuente `"pc"` | Escuchar el sonido que sale por los altavoces del PC |
| `audio.mic` | fuente `"mic"` | Escuchar el micrófono del PC |
| `audio.phone` | fuente `"phone"` | Escuchar el micrófono del móvil |
| `stt` | `ctx.stt` | Convertir voz en texto en el PC (Whisper local) |
| `ai` | `ctx.ai` | Enviar texto a la IA generativa (el modelo que hayas elegido en la pestaña IA) |
| `network` | `ctx.http` | Acceder a los sitios web que declare en «network» |
| `notify` | `ctx.notify` | Enviar avisos al móvil |
| `idle` | `ctx.set_idle` | Mostrar iconos y textos cortos bajo el reloj del móvil en reposo |
| `office` | `ctx.office` | Leer del Outlook de escritorio los correos sin leer y tus reuniones de hoy y mañana (asunto, hora y enlace), y abrir enlaces de reuniones de Teams |
| `teams` | `ctx.teams` | Ver si estás en una reunión de Teams (micro, cámara, mano) y controlarla: silenciar, cámara, mano y colgar (si la API de Teams no está disponible, pone Teams en primer plano y le manda sus atajos de teclado) |
| `teams.chat` | `ctx.teams.notices` | Leer de Windows los avisos que muestra Teams (remitente y texto de mensajes y llamadas) para reenviarlos al móvil |

Las APPs creadas con IA no usan `office` ni `teams`: son solo para APPs que revisas e instalas tú.

Pide **solo lo que necesitas**: quien instale tu APP lee la lista.

## Ajustes

Los `settings` del manifiesto generan automáticamente el formulario del panel (*Ajustes* en la APP) y
llegan a tu código en `ctx.settings`. Tipos:

```json
"settings": [
  {"key": "idioma", "label": "Idioma", "type": "select", "default": "es",
   "options": [{"value": "es", "label": "Español"}, {"value": "en", "label": "Inglés"}]},
  {"key": "carpeta", "label": "Nombre", "type": "text", "default": ""},
  {"key": "minutos", "label": "Cada cuántos minutos", "type": "number", "default": 5},
  {"key": "avisos", "label": "Avisar", "type": "bool", "default": true},
  {"key": "ia", "label": "IA que usa", "type": "ai_model", "default": ""}
]
```

`key`: minúsculas, números y `_`. Los valores se validan al guardarlos; los desconocidos se descartan.

El tipo `ai_model` deja elegir uno de los modelos de la pestaña *IA* (el valor `""` es «el modelo activo»). En
tu código pásalo a la IA: `await ctx.ai.complete(system, user, model=ctx.settings["ia"])`. Si ese modelo ya no
existe, se usa el activo.

## Qué puede importar tu código (y por qué)

Antes de instalar, el asistente **analiza el código** (sin ejecutarlo) y lo clasifica:

- **Seguro**: solo usa módulos de cálculo y texto de la biblioteca estándar (`asyncio`, `json`, `re`,
  `math`, `time`, `datetime`, `random`, `statistics`, `collections`, `dataclasses`, `typing`, `hashlib`,
  `base64`, `html`, `string`, `itertools`, `functools`, `zoneinfo`, `uuid`…) y `asistente.appkit`.
  Se instala con un aviso normal.
- **Avanzado**: usa algo más (`os`, `subprocess`, `socket`, `open()`, `eval`…). Se puede instalar, pero
  el panel muestra los hallazgos línea a línea y exige aceptar el riesgo de forma explícita.

Lo que no está permitido de ninguna forma (ni siquiera «avanzado») son los intentos de salir de la jaula:
`__class__`, `__subclasses__`, `__globals__`, marcos de pila, etc. Las APPs **creadas con IA** solo pueden
ser «seguras».

Si tu APP necesita internet usa `ctx.http` con el permiso `network`, no `urllib` ni `socket`: así la
persona ve a qué dominios se conecta.

## Publicar y compartir

### En un repositorio de GitHub

Sube tu carpeta con `app.json` en la raíz del repositorio (o en una subcarpeta). Para instalarla basta con
pegar la dirección en la pestaña **APPs → Instalar una APP**:

| Dirección | Qué instala |
|---|---|
| `https://github.com/usuario/repo` | Rama `main` (o `master`), `app.json` en la raíz |
| `https://github.com/usuario/repo/tree/rama/ruta/mi-app` | Una subcarpeta de una rama concreta |
| `https://ejemplo.com/mi-app.zip` | Un `.zip` público por `https` |

También se puede escribir la subcarpeta en el campo *Subcarpeta*.

### En un `.zip`

Cualquier APP instalada se puede **exportar** (*Exportar .zip*) y pasar a otra persona. Para instalar:
*Elegir .zip…*. Límites del paquete: 5 MB comprimido, 20 MB descomprimido, 200 ficheros. Solo se admiten
`.py`, `.json`, `.md`, `.txt`, `.png`, `.svg`, `.jpg`, `.jpeg` y `.webp`; los ejecutables (`.exe`, `.dll`,
`.bat`, `.ps1`, `.js`, `.sh`…) se rechazan, igual que las rutas absolutas, `..` y los enlaces simbólicos.

### Publicar en la comunidad (Dash)

La forma más fácil de que otras personas instalen tu APP: súbela en **https://dash.pirueta.online/apps**
(*Publica la tuya*) con tu cuenta de GitHub o Google.

1. Comprime la carpeta de tu APP en un `.zip` (con `app.json` en la raíz, o dentro de una única carpeta).
2. Súbela. Dash comprueba el formato (mismas reglas y límites que arriba), el manifiesto, la sintaxis y
   pasa el análisis de código; después la **reempaqueta** de forma limpia y espera a que una persona
   administradora la revise. Verás su estado en *Tus APPs* (en revisión / publicada / rechazada, con nota).
3. Al publicarse aparece en la pestaña **APPs → Catálogo** de todos los asistentes, marcada como
   «comunidad». El asistente descarga el paquete, **comprueba su SHA-256** contra el del catálogo y vuelve a
   revisarlo (permisos y código) antes de instalar.

Reglas: máximo 10 APPs por cuenta y 10 subidas al día; el `id` es tuyo mientras la APP exista (nadie más
puede subir versiones con ese id) y no puede ser uno reservado (`translator`, `office`, `teams`…); para
actualizar, sube el mismo `id` con una `version` mayor (no se puede reescribir una versión ya publicada).
Las APPs con código «avanzado» (que sale de lo que ofrece el SDK) se revisan con más detalle. Cualquier
persona con cuenta puede avisar de un problema desde la ficha de la APP; las APPs que incumplan las normas
(malware, recogida de datos sin aviso, derechos de terceros…) se retiran. Al borrar tu cuenta se borran tus APPs.

### Aparecer en un catálogo propio

El catálogo de la pestaña **APPs** lee uno o varios `index.json` (por defecto el de Dash y el de este
repositorio, `apps/index.json`). Dash sirve el suyo en `https://dash.pirueta.online/store/index.json`. Formato:

```json
{
  "apps": [
    {
      "id": "cronometro",
      "name": "Cronómetro",
      "repo": "https://github.com/bnt4041/asistente_incell",
      "subdir": "apps/cronometro",
      "description": "Cronómetro con vueltas.",
      "author": "Asistente",
      "icon": "⏱",
      "version": "1.0.0"
    }
  ]
}
```

- `id`, `name` y `repo` son obligatorios; `repo` es una dirección de GitHub o un `.zip` `https`.
- `subdir` es opcional (ruta dentro del repositorio, sin `..`).
- `sha256` es opcional (64 caracteres hexadecimales): si está, el asistente rechaza un `.zip` que no coincida.
  `community: true` y `permissions` (lista) los rellena Dash para mostrar el origen y lo que pedirá la APP.
- Las entradas inválidas se ignoran. Instalar desde el catálogo pasa por el mismo flujo de revisión que
  cualquier otro origen: el catálogo **no concede confianza**.
- Para usar otro catálogo (el de tu empresa, por ejemplo) arranca el asistente con la variable de entorno
  `ASISTENTE_APPS_INDEX=https://…/index.json` (varios, separados por comas; si un id se repite, gana el primero).

También puedes proponer tu APP en el catálogo de este repositorio: súbela a un repositorio público y abre una
*pull request* que añada una entrada a `apps/index.json`.

## Crear APPs con IA

En **APPs → Crear una APP con IA** describes lo que quieres («un Pomodoro con un botón para empezar un
temporizador de 25 minutos que me avise al terminar»). El asistente envía a la IA (el modelo activo de la
pestaña *IA*) una referencia compacta de este SDK y recibe un `app.json` y un `main.py`.

- Lo que devuelve se trata como **código ajeno**: se valida el manifiesto y se analiza el código en modo
  estricto; si se sale de lo que ofrece el SDK, se le pide una corrección (una vez).
- Nada se instala solo: ves permisos, hallazgos y código completo y decides si instalar.
- La descripción se envía a la IA; no incluyas datos privados en ella.

La referencia que recibe la IA es la misma que esta guía, resumida: si cambias el SDK, actualiza
`server/asistente/appsys/generator.py`.

## Probar sin móvil

- El **emulador del móvil** (panel de la derecha, pestaña *Panel*) dibuja tu casilla igual que el teléfono
  y los botones funcionan.
- Mientras desarrollas, arranca un servidor aparte con datos aislados para no tocar los tuyos:

```powershell
$env:ASISTENTE_DATA_DIR = "$env:TEMP\asistente-dev"
cd server
python -m asistente --port 8799 --no-tray --host 127.0.0.1
```

  y abre `http://127.0.0.1:8799`. Si instalas una APP con el mismo `id`, se actualiza (queda desactivada
  hasta que aceptes de nuevo los permisos).
- Las APPs en sí no necesitan tests especiales: `server/tests/test_apps_examples.py` muestra cómo instalar
  y ejecutar una con un `Hub` de prueba y llamar a `on_action`.

## Seguridad: qué garantiza y qué no

**Una APP es código Python que se ejecuta en tu PC dentro del proceso del asistente. No es un sandbox.**
Las barreras (permisos, análisis estático, límites de red y de paquete) reducen sorpresas y hacen visible
lo que una APP dice que hará, pero **no sustituyen a la confianza**: instala solo APPs de gente o de
repositorios que conozcas, y lee el código en la pantalla de revisión, sobre todo si es «avanzado».

Lo que sí hace el asistente:

- Muestra permisos, análisis y código **antes** de instalar; nada se ejecuta durante la revisión.
- Exige aceptar los permisos al activar y de nuevo si una actualización los cambia.
- Rechaza paquetes con ejecutables, rutas peligrosas, enlaces simbólicos o tamaños excesivos.
- Limita `ctx.http` a los dominios declarados y `ctx.ai`/`ctx.http` por minuto.
- Aísla fallos: una excepción en una APP no detiene el servidor ni las demás APPs.
- Mantiene las APPs incluidas (como el Traductor) de solo lectura: no se pueden quitar ni sobrescribir.

El audio nunca sale del PC: la voz se convierte en texto con Whisper local y, en el Traductor, solo el
texto se envía a la IA para traducirlo.

## Apéndice: el Traductor

Está en [`server/asistente/builtin_apps/translator/`](../server/asistente/builtin_apps/translator) y es
un buen ejemplo avanzado: escucha tres fuentes a la vez con `ctx.audio.utterances`, transcribe con
`ctx.stt`, traduce con `ctx.ai.complete` usando las últimas frases como contexto, y muestra chips para
activar/desactivar cada fuente con `button(..., selected=True)`.

## Apéndice: Office y Teams

Está en [`server/asistente/builtin_apps/office/`](../server/asistente/builtin_apps/office). Muestra en una
casilla grande los correos sin leer y las próximas reuniones del Outlook de escritorio, avisa antes de cada
una (y de correos nuevos), pone en el reloj de reposo del móvil el contador de correo, la próxima reunión y
si estás en una llamada, ofrece **Unirse** a la reunión con enlace de Teams y, durante una reunión de Teams,
botones para silenciar, cámara, levantar la mano y colgar. Todo es local:

- **Outlook:** hace falta el **Outlook clásico abierto** (el «nuevo Outlook» no ofrece COM). Se consulta cada
  minuto con PowerShell y `GetActiveObject`: si Outlook está cerrado, no se abre; solo se lee la bandeja de
  entrada predeterminada y su calendario (nada se envía, mueve ni marca como leído).
- **Teams con su API (cliente nuevo):** activa *Teams → Ajustes → Privacidad → API de aplicaciones de terceros
  → Activar API* (si tu organización la ha deshabilitado, el apartado no aparece o sale en gris). La primera
  vez, al estar en una reunión, Teams pregunta si permites la conexión («Asistente»); al aceptar entrega un
  token que se guarda en el almacén de credenciales de Windows. Con la API se ve el estado (silenciado,
  cámara, mano, grabando) y los botones lo reflejan.
- **Teams sin la API (control básico):** los botones mandan a Teams sus atajos de teclado (Ctrl+Mayús+M micro,
  O cámara, K mano, H colgar): se pone la ventana de Teams delante, se pulsa y se devuelve el primer plano a lo
  que tenías. Si Teams no queda delante, **no se teclea nada** (nunca llega a otra aplicación). No se ve el
  estado y el PC parpadea al pulsar.
- **Avisos de Teams** (permiso `teams.chat`, con o sin API): Windows guarda los avisos que muestra cada
  aplicación en su base `wpndatabase.db`; la APP la abre en **solo lectura** y mira solo los de Teams cada
  3 s: reenvía al móvil el remitente y el texto de cada mensaje nuevo, avisa de las llamadas entrantes y
  muestra el contador de no leídos del icono de Teams. Requiere que Teams tenga activados sus avisos en
  Windows; si los cierras del centro de notificaciones antes de 3 s pueden perderse.
- Los servicios van por `ctx.office` y `ctx.teams`, así que la APP es de nivel «seguro» (sin `subprocess`
  ni `socket` en su código).

# Asistente IA para Android

Convierte un Android en un panel siempre encendido, conectado por Wi-Fi a tu PC: avisos de
Claude (tarea terminada, te necesita), rendimiento del equipo, widgets ampliables y, más
adelante, voz y traducción. Proyecto de código abierto (licencia por decidir), no oficial.

Detalles de diseño, estado y pendientes: [PLAN.md](PLAN.md).

## Usarlo (Windows)

1. Ejecuta `dist\Asistente\Asistente.exe`. Aparece un icono junto al reloj; con clic derecho:
   **Abrir panel · Emulador del móvil · Vincular móvil / descargar APK · Iniciar con Windows · Salir**.
2. En el panel, **Claude → Instalar hooks** para recibir los avisos de Claude Code. Se añaden a
   `~/.claude/settings.json` respetando lo que ya tengas (con copia de seguridad) y valen para
   sesiones nuevas.
3. **Vincular el móvil:** escanea el QR con la cámara (misma Wi-Fi), descarga e instala la app y
   pulsa «Abrir en la app».
4. Sin móvil a mano, el **emulador** (ventana aparte) hace de pantalla del teléfono.
5. **Atajos** (pestaña del panel): crea botones que abren una app o web, pulsan una combinación
   de teclas o lanzan un comando en el PC, o abren una app del móvil. Hay ~60 predefinidos
   (Chrome, Claude, Outlook, Teams, teclas multimedia…) que se detectan entre tus aplicaciones.
   Los atajos muestran el **logo original**: el icono de la aplicación instalada en el PC, el favicon
   de la web, o el icono real del paquete en las apps del móvil. Si no hay logo, se usa el emoji.
6. **Launcher** (pestaña del panel): diseña la pantalla del móvil en una rejilla, con varias
   páginas que se cambian deslizando; arrastra widgets y atajos, muévelos y redimensiónalos.
   «Guardar y enviar» actualiza los móviles conectados al instante. Solo diseñas el vertical:
   en **horizontal** el móvil usa las mismas páginas, recolocadas solas (el selector
   Vertical / Horizontal te lo enseña). Los widgets ajustan su contenido al tamaño de su casilla.
   **✨ Autoacoplar con IA** reorganiza los widgets y atajos como propuesta (la revisas y la guardas);
   necesita tu clave de la API de Anthropic en *Panel → IA para ordenar el launcher*. «Ordenar sin IA»
   hace lo mismo sin clave, de forma más simple.
7. **App ya instalada:** *Ajustes → Escanear QR del PC* y apunta al QR del panel (Vincular el móvil).
   *Ajustes → Buscar actualizaciones* descarga la versión nueva desde el PC (sin navegador); si hay
   una, también aparece «Actualizar» en la barra de estado. Para ofrecer una versión nueva sube
   `versionCode` en `android/app/build.gradle.kts` y recompila con `-BuildApk`.
8. **Tema:** botón ◐ / ☀ / ☾ de la cabecera del panel (automático, claro, oscuro). La app del
   móvil tiene el mismo ajuste en sus opciones.

9. **APPs** (pestaña del panel): pequeñas aplicaciones para el móvil que se ejecutan en el PC y aparecen
   como casillas del launcher. Viene el **Traductor** de serie: al activarlo y pulsar su botón traduce
   en directo lo que suena en el PC, el micrófono del PC o el del móvil (voz → texto con Whisper local;
   solo el texto se traduce con Claude, con tu clave). Se pueden instalar más desde un catálogo, desde
   un repositorio de GitHub o un `.zip` (siempre con revisión de permisos y código antes), exportar y
   **crearlas con IA** describiéndolas. Guía para desarrolladores: [docs/APPS.md](docs/APPS.md); ejemplo en
   [apps/cronometro](apps/cronometro). Para el Traductor con el móvil como micrófono hace falta la app
   0.3.0 o superior (pide el permiso del micrófono la primera vez).
   La interfaz usa la tipografía **Manrope** y los iconos de [Lucide](https://lucide.dev) (ISC), ambos incluidos en
   el asistente (sin internet); en el Traductor puedes elegir qué IA usa y verlo a **pantalla completa**.
10. **IA** (pestaña del panel): elige qué modelo usan el Autoacople, la creación de APPs y las APPs que piden
   IA (como el Traductor). Modelos de la **nube** con tus claves (Anthropic, OpenAI, DeepSeek o cualquier API
   compatible con OpenAI, p. ej. OpenRouter, Groq o LM Studio) y modelos **locales** que se ejecutan en tu PC
   con llama.cpp, sin internet ni clave: *En este PC → Instalar el motor* (una vez, CPU o GPU Vulkan) y
   descarga un modelo sugerido (Qwen3, Llama 3.2, Gemma 3…) o cualquier `.gguf` de Hugging Face. Las
   descargas se verifican con su huella SHA-256 y nada se descarga sin pulsar el botón. Sin modelo elegido se
   sigue usando Claude con tu clave de Anthropic. El modelo local se **precarga al arrancar el asistente** y
   queda en memoria, así la primera pregunta no espera a que cargue (ocupa RAM mientras tanto, p. ej. ~5 GB
   un 7B Q4): se desactiva con *Mantener la IA local lista*, y entonces carga al primer uso y se descarga a los
   10 min sin uso. También hay *Cargar ahora* y *Descargar de memoria*; el Traductor la carga al pulsar Traducir.
11. **Avisos y pantalla del móvil** (panel → *Avisos y pantalla del móvil*; app 0.5.0 o superior): cuando el móvil está parado (sin tocarlo durante 30 s – 10 min, a tu gusto) muestra un **reloj grande con la fecha pequeña**; las APPs pueden poner iconos y avisos cortos bajo la hora (permiso `idle`, ver [docs/APPS.md](docs/APPS.md); el cronómetro de ejemplo lo hace). Los **avisos** hacen que el borde de la pantalla **brille en pulsos** con el color del nivel y se ven sobre el fondo **difuminado**; cada efecto se puede desactivar, suena un **timbre** a tu elección (timbre, suave, alerta o sin sonido) y tú eliges si el aviso se **lee en voz alta** o no (el timbre suena antes que la voz).
12. **Uso de la IA y de Claude en el widget Equipo:** además de CPU, RAM, disco y red, muestra la IA activa (si es local, lo que consume `llama-server`) y cuántas llamadas ha hecho hoy, y el uso de Claude: tokens de las últimas 5 h y 7 días, leídos de tus sesiones locales de Claude Code. Para ver el **% de los límites del plan y cuándo se reinician** (Pro/Max), pulsa *Panel → Claude → Activar límites del plan*: añade a `~/.claude/settings.json` una línea de estado mínima que solo guarda esos datos en tu PC (con copia de seguridad; si ya tienes una línea de estado propia no la sustituye). Se actualiza con cada respuesta de Claude Code en sesiones nuevas.
13. **Office y Teams** (APP incluida, se activa en la pestaña *APPs*): correos sin leer y reuniones de hoy y mañana de tu **Outlook de escritorio** (el clásico, abierto), aviso antes de cada reunión y de correos nuevos, contador y próxima reunión bajo el reloj de reposo, botón **Unirse** a la reunión de Teams, **avisos de mensajes y llamadas de Teams** en el móvil y **silenciar, cámara, mano y colgar** desde él. Todo local, sin cuentas en la nube; con la API de Teams (*Ajustes → Privacidad → API de aplicaciones de terceros*, si tu organización la permite) ves además el estado de la reunión; sin ella, el control es básico (atajos de teclado) y los avisos salen de los que Windows muestra (ver [docs/APPS.md](docs/APPS.md#apéndice-office-y-teams)).
14. **El móvil sigue al PC aunque cambie su IP** (app 0.5.3 o superior): al vincular, la app guarda también el **nombre del equipo** y un **identificador** del servidor. Si la IP guardada deja de responder, prueba el nombre (`MI-PC` y `MI-PC.local`) y, si tampoco, **busca el PC en la red** (anuncio mDNS `_asistente._tcp`, que el servidor publica y renueva al cambiar de IP); al encontrarlo guarda la IP nueva solo. El anuncio no lleva el token, así que sigue haciendo falta haber vinculado antes. Si tu red bloquea mDNS (redes de invitados, algunos routers), reserva una IP fija para el PC en el router.

La primera vez, Windows puede pedir permiso de firewall: el móvil necesita llegar al puerto 8765.

## Compilar

```powershell
# Una vez: JDK 17 + SDK de Android (acepta la licencia de Google de forma interactiva)
.\tools\setup-android-sdk.ps1

# APK de la app móvil
. .\tools\env.ps1
cd android; .\gradlew.bat assembleDebug

# Exe de Windows (incluye el APK). Requiere server\.venv con:  pip install -e ".[tray,voice,build]"
.\tools\build-exe.ps1            # carpeta dist\Asistente\ (recomendado)
.\tools\build-exe.ps1 -OneFile   # un único Asistente.exe (arranca más despacio)
.\tools\build-exe.ps1 -BuildApk  # recompila también el APK
.\tools\build-exe.ps1 -DistPath C:\ruta   # otra carpeta de salida (si el exe actual está en marcha)
```

**Firma del APK.** El APK se firma con el certificado propio `android/signing/asistente.jks` (datos en `android/signing/keystore.properties`; ambos están fuera de git). **Haz una copia de seguridad de esa carpeta**: sin el mismo certificado, una versión nueva no se instala sobre la anterior (habría que desinstalar la app). En otro equipo, sin esa carpeta, se firma con la clave de depuración de Android. Para crear otro: `keytool -genkeypair -keystore android/signing/asistente.jks -alias asistente -keyalg RSA -keysize 4096 -validity 10950`.

## Desarrollo

```powershell
cd server
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,tray,voice,build]"
.\.venv\Scripts\python.exe -m pytest -q                         # tests del servidor
.\.venv\Scripts\python.exe -m asistente --open                  # servidor + panel
# Datos aislados (no toca tu configuración real):  $env:ASISTENTE_DATA_DIR = "$env:TEMP\asistente-dev"
cd ..\android; .\gradlew.bat testDebugUnitTest                  # tests de la app
```

## Seguridad (resumen)

- El WebSocket del móvil escucha en la LAN y se autentica con token. **Aún sin cifrar**: úsalo solo
  en tu red de casa; TLS con huella fijada está previsto.
- El panel, el emulador y el endpoint de hooks solo responden desde el propio PC, validan la
  cabecera `Host` y exigen una cabecera propia en las escrituras.
- Los logos de apps y webs del PC se piden con el token (`/api/shortcut-icon/<id>`); de las webs solo se
  descarga el icono del propio dominio del atajo, nunca de servicios de terceros.
- La vinculación usa códigos temporales aleatorios con límite de intentos fallidos.
- Los atajos del PC se ejecutan por identificador: el móvil nunca envía rutas, comandos ni teclas,
  y puedes desactivar «Atajos desde el móvil» en el panel. Quien tenga el token puede lanzar los
  atajos que hayas creado (también los de tipo comando), así que no compartas el token.

## Puente por internet (Dash)

Si el Wi-Fi del móvil es malo, el PC y el móvil pueden verse a través de un relé HTTPS, por ejemplo <https://dash.pirueta.online>. Crea tu clave en la web del relé, y en el panel del PC activa **Puente por internet (Dash)** (dirección + clave). Al vincular el móvil por QR recibe también el puente y lo usa como último recurso cuando la red local no responde (la barra de estado muestra «· por el puente»). Solo viajan el WebSocket de la app, la versión, el APK y los iconos; el panel nunca se expone. El token del PC sigue haciendo falta.

## Compilar el exe desde Linux

`tools/build-exe-wine.sh` compila el exe con PyInstaller bajo Wine (imagen `tobix/pywine`). Es una compilación cruzada: prueba el resultado en un Windows real.

## Licencia

Apache License 2.0 (ver `LICENSE`).

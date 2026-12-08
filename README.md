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

La primera vez, Windows puede pedir permiso de firewall: el móvil necesita llegar al puerto 8765.

## Compilar

```powershell
# Una vez: JDK 17 + SDK de Android (acepta la licencia de Google de forma interactiva)
.\tools\setup-android-sdk.ps1

# APK de la app móvil
. .\tools\env.ps1
cd android; .\gradlew.bat assembleDebug

# Exe de Windows (incluye el APK). Requiere server\.venv con:  pip install -e ".[tray,build]"
.\tools\build-exe.ps1            # carpeta dist\Asistente\ (recomendado)
.\tools\build-exe.ps1 -OneFile   # un único Asistente.exe (arranca más despacio)
.\tools\build-exe.ps1 -BuildApk  # recompila también el APK
.\tools\build-exe.ps1 -DistPath C:\ruta   # otra carpeta de salida (si el exe actual está en marcha)
```

## Desarrollo

```powershell
cd server
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,tray,build]"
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
- La vinculación usa códigos temporales aleatorios con límite de intentos fallidos.
- Los atajos del PC se ejecutan por identificador: el móvil nunca envía rutas, comandos ni teclas,
  y puedes desactivar «Atajos desde el móvil» en el panel. Quien tenga el token puede lanzar los
  atajos que hayas creado (también los de tipo comando), así que no compartas el token.

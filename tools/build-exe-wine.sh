#!/usr/bin/env bash
# Compila el exe de Windows desde Linux con PyInstaller bajo Wine (imagen tobix/pywine:3.12).
#   tools/build-exe-wine.sh [salida]       # por defecto ./dist-wine
# Es la misma receta que tools/build-exe.ps1 (sin la parte del APK, que se compila aparte).
# Aviso: es una compilación cruzada; el exe resultante hay que probarlo en un Windows real.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/dist-wine}"
mkdir -p "$OUT"
docker run --rm -v "$ROOT":/src:ro -v "$OUT":/out -v asistente-wine-pip:/wine-pip-cache \
  tobix/pywine:3.12 bash -euo pipefail -c '
    rm -rf /build && mkdir /build && cp -r /src/server /build/server && cd /build/server
    wine python -m pip install --quiet --disable-pip-version-check ".[tray,voice,build]"
    # numpy 2.x usa funciones de la CRT que Wine aún no implementa; con 1.26 se puede analizar y empaquetar.
    wine python -m pip install --quiet --disable-pip-version-check "numpy==1.26.4"
    mkdir -p assets
    wine python -c "from asistente.tray import icon_image; icon_image(256).save(r\"assets/icon.ico\", sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
    SAFE=$(wine python -c "from asistente.appsys.lint import SAFE_MODULES; print(\" \".join(sorted(m for m in SAFE_MODULES if not m.startswith(\"asistente\"))))" | tr -d "\r")
    HIDDEN=(); for m in $SAFE; do HIDDEN+=(--hidden-import "$m"); done
    wine python -m PyInstaller --noconfirm --clean --windowed --noupx --onedir \
      --name Asistente --icon assets/icon.ico \
      --add-data "asistente/static;asistente/static" \
      --add-data "asistente/apk;asistente/apk" \
      --add-data "asistente/builtin_apps;asistente/builtin_apps" \
      --collect-submodules uvicorn --hidden-import pystray._win32 \
      --collect-all faster_whisper --collect-all ctranslate2 --collect-all onnxruntime --collect-all av \
      --collect-all soundcard --collect-all zeroconf --collect-all ifaddr --hidden-import numpy --hidden-import cffi \
      "${HIDDEN[@]}" --distpath /out --workpath build/pyi --specpath . launcher.py
  '
echo ">> Listo: $OUT/Asistente/Asistente.exe"

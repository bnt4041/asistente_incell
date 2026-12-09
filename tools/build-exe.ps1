<#
  Genera el ejecutable de Windows del asistente con PyInstaller.

    .\tools\build-exe.ps1               # carpeta dist\Asistente\ (arranque rápido; recomendado)
    .\tools\build-exe.ps1 -OneFile      # un único Asistente.exe (arranca más despacio)
    .\tools\build-exe.ps1 -BuildApk     # recompila antes el APK de Android

  Incluye dentro del paquete el APK de la app móvil (android\app\build\outputs\apk\debug),
  que el panel ofrece para descargar y vincular.
  Requisitos: server\.venv con  pip install -e ".[tray,voice,build]"
#>
param(
    [switch]$BuildApk,
    [switch]$OneFile,
    [string]$DistPath = ''   # carpeta de salida (por defecto dist\); úsala si el exe actual está en marcha
)
$ErrorActionPreference = 'Stop'

$root   = Split-Path $PSScriptRoot -Parent
$dist   = if ($DistPath) { $DistPath } else { Join-Path $root 'dist' }
$server = Join-Path $root 'server'
$py     = Join-Path $server '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw "Falta el entorno virtual: $py" }

# --- 1. APK ------------------------------------------------------------------
if ($BuildApk) {
    . (Join-Path $PSScriptRoot 'env.ps1')
    Push-Location (Join-Path $root 'android')
    try { .\gradlew.bat assembleDebug --console=plain -q; if ($LASTEXITCODE) { throw 'Falló la compilación del APK' } }
    finally { Pop-Location }
}
$apkSrc = Join-Path $root 'android\app\build\outputs\apk\debug\app-debug.apk'
$apkDst = Join-Path $server 'asistente\apk\asistente.apk'
if (Test-Path $apkSrc) {
    Copy-Item $apkSrc $apkDst -Force
    Write-Host ">> APK incluido: $([math]::Round((Get-Item $apkDst).Length / 1MB, 1)) MB"
    # Firma: con el certificado propio de android\signing (si falta, Android firma con la clave de depuración).
    $sdk = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
    $apksigner = Get-ChildItem (Join-Path $sdk 'build-tools') -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName 'apksigner.bat' } | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($apksigner) {
        $dn = (& $apksigner verify --print-certs $apkDst 2>$null | Where-Object { $_ -like '*certificate DN*' } | Select-Object -First 1)
        if ($dn) { Write-Host ">> Firma: $($dn -replace '^.*certificate DN:\s*', '')" }
        if ($dn -and $dn -notmatch 'Asistente IA') { Write-Warning 'El APK NO está firmado con el certificado propio (falta android\signing\keystore.properties).' }
    }
    # Ficha de versión junto al APK: la app instalada la consulta para actualizarse sola.
    $metaSrc = Join-Path $root 'android\app\build\outputs\apk\debug\output-metadata.json'
    $metaDst = Join-Path $server 'asistente\apk\asistente.json'
    if (Test-Path $metaSrc) {
        $el = (Get-Content $metaSrc -Raw | ConvertFrom-Json).elements | Select-Object -First 1
        $sha = (Get-FileHash $apkDst -Algorithm SHA256).Hash.ToLower()
        $json = @{ versionCode = [int]$el.versionCode; versionName = [string]$el.versionName; sha256 = $sha } | ConvertTo-Json
        [IO.File]::WriteAllText($metaDst, $json, (New-Object Text.UTF8Encoding($false)))
        Write-Host ">> Versión de la app: $($el.versionName) (código $($el.versionCode))"
    } else {
        Remove-Item $metaDst -ErrorAction SilentlyContinue
        Write-Warning 'Sin output-metadata.json: la app no sabrá si hay actualización (usa -BuildApk).'
    }
} else {
    Write-Warning 'No hay APK compilado: el exe no podrá ofrecer la descarga (usa -BuildApk).'
    Remove-Item $apkDst -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $server 'asistente\apk\asistente.json') -ErrorAction SilentlyContinue
}

# --- 2. Icono ----------------------------------------------------------------
$assets = Join-Path $server 'assets'
New-Item -ItemType Directory -Force $assets | Out-Null
$ico = Join-Path $assets 'icon.ico'
Push-Location $server
try {
    & $py -c "from asistente.tray import icon_image; icon_image(256).save(r'$ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
    if ($LASTEXITCODE) { throw 'No se pudo generar el icono' }

    # --- 3. PyInstaller ------------------------------------------------------
    $mode = if ($OneFile) { '--onefile' } else { '--onedir' }
    # Las APPs se cargan desde ficheros, así que PyInstaller no ve lo que importan: se añaden a mano los
    # módulos que el analizador de APPs considera seguros (los que puede usar cualquier APP instalada).
    $safe = & $py -c "from asistente.appsys.lint import SAFE_MODULES; print(' '.join(sorted(m for m in SAFE_MODULES if not m.startswith('asistente'))))"
    if ($LASTEXITCODE) { throw 'No se pudo leer la lista de módulos de las APPs' }
    $hidden = @()
    foreach ($m in ($safe -split '\s+' | Where-Object { $_ })) { $hidden += @('--hidden-import', $m) }
    # PyInstaller escribe su progreso por stderr: en Windows PowerShell 5.1 eso abortaría el script.
    $ErrorActionPreference = 'Continue'
    & $py -m PyInstaller --noconfirm --clean --windowed $mode `
        --name Asistente --icon $ico `
        --add-data "$server\asistente\static;asistente\static" `
        --add-data "$server\asistente\apk;asistente\apk" `
        --add-data "$server\asistente\builtin_apps;asistente\builtin_apps" `
        --collect-submodules uvicorn --hidden-import pystray._win32 `
        --collect-all faster_whisper --collect-all ctranslate2 --collect-all onnxruntime --collect-all av `
        --collect-all soundcard --collect-all zeroconf --collect-all ifaddr --hidden-import numpy --hidden-import cffi `
        @hidden `
        --distpath $dist `
        --workpath (Join-Path $server 'build\pyi') `
        --specpath (Join-Path $server 'build') `
        (Join-Path $server 'launcher.py')
    if ($LASTEXITCODE) { throw 'PyInstaller falló' }
}
finally { Pop-Location }

$exe = if ($OneFile) { Join-Path $dist 'Asistente.exe' } else { Join-Path $dist 'Asistente\Asistente.exe' }
Write-Host ">> Listo: $exe"

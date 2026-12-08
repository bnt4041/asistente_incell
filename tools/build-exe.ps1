<#
  Genera el ejecutable de Windows del asistente con PyInstaller.

    .\tools\build-exe.ps1               # carpeta dist\Asistente\ (arranque rápido; recomendado)
    .\tools\build-exe.ps1 -OneFile      # un único Asistente.exe (arranca más despacio)
    .\tools\build-exe.ps1 -BuildApk     # recompila antes el APK de Android

  Incluye dentro del paquete el APK de la app móvil (android\app\build\outputs\apk\debug),
  que el panel ofrece para descargar y vincular.
  Requisitos: server\.venv con  pip install -e ".[tray,build]"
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
    # PyInstaller escribe su progreso por stderr: en Windows PowerShell 5.1 eso abortaría el script.
    $ErrorActionPreference = 'Continue'
    & $py -m PyInstaller --noconfirm --clean --windowed $mode `
        --name Asistente --icon $ico `
        --add-data "$server\asistente\static;asistente\static" `
        --add-data "$server\asistente\apk;asistente\apk" `
        --collect-submodules uvicorn --hidden-import pystray._win32 `
        --distpath $dist `
        --workpath (Join-Path $server 'build\pyi') `
        --specpath (Join-Path $server 'build') `
        (Join-Path $server 'launcher.py')
    if ($LASTEXITCODE) { throw 'PyInstaller falló' }
}
finally { Pop-Location }

$exe = if ($OneFile) { Join-Path $dist 'Asistente.exe' } else { Join-Path $dist 'Asistente\Asistente.exe' }
Write-Host ">> Listo: $exe"

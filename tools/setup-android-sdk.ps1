<#
  Instala, sin permisos de administrador y sin tocar el PATH global:
    - JDK 17 (Eclipse Temurin)  -> %LOCALAPPDATA%\Programs\jdk-17
    - Android SDK (cmdline-tools, platform-tools, plataforma 35, build-tools)
                                -> %LOCALAPPDATA%\Android\Sdk
  Es idempotente: lo que ya existe se omite.
  Después, en cada sesión:  . .\tools\env.ps1

  Las licencias del SDK se aceptan de forma interactiva, o con -AcceptLicenses
  si ya las has leído y las aceptas.
#>
param([switch]$AcceptLicenses)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$jdkDir = Join-Path $env:LOCALAPPDATA 'Programs\jdk-17'
$sdk    = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
$tmp    = Join-Path $env:TEMP 'asistente-setup'
New-Item -ItemType Directory -Force $tmp | Out-Null

# --- JDK 17 ---------------------------------------------------------------
if (-not (Test-Path "$jdkDir\bin\java.exe")) {
    Write-Host '>> Descargando JDK 17 (Temurin)...'
    $zip = Join-Path $tmp 'jdk17.zip'
    Invoke-WebRequest 'https://api.adoptium.net/v3/binary/latest/17/ga/windows/x64/jdk/hotspot/normal/eclipse' -OutFile $zip
    $ex = Join-Path $tmp 'jdk-extract'
    Remove-Item $ex -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive $zip $ex
    $inner = Get-ChildItem $ex -Directory | Select-Object -First 1
    New-Item -ItemType Directory -Force (Split-Path $jdkDir) | Out-Null
    Move-Item $inner.FullName $jdkDir
} else { Write-Host '>> JDK 17 ya instalado.' }

# --- Android command-line tools -------------------------------------------
$sdkmanager = Join-Path $sdk 'cmdline-tools\latest\bin\sdkmanager.bat'
if (-not (Test-Path $sdkmanager)) {
    Write-Host '>> Descargando Android command-line tools...'
    $zip = Join-Path $tmp 'cmdline-tools.zip'
    Invoke-WebRequest 'https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip' -OutFile $zip
    $ex = Join-Path $tmp 'cmdline-extract'
    Remove-Item $ex -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive $zip $ex
    $dest = Join-Path $sdk 'cmdline-tools\latest'
    New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
    Move-Item (Join-Path $ex 'cmdline-tools') $dest
} else { Write-Host '>> cmdline-tools ya instalados.' }

# --- Paquetes del SDK -----------------------------------------------------
$env:JAVA_HOME = $jdkDir
$env:Path = "$jdkDir\bin;$env:Path"
# La licencia del Android SDK es un contrato con Google: la acepta la persona que ejecuta el
# script (de forma interactiva), o explícitamente con -AcceptLicenses.
if ($AcceptLicenses) {
    Write-Host '>> Aceptando licencias del Android SDK (-AcceptLicenses)...'
    # Se redirige un fichero con respuestas 'y' (la tubería de PowerShell 5.1 no llega a sdkmanager.bat).
    $yes = Join-Path $tmp 'yes.txt'
    Set-Content $yes -Value ((1..30 | ForEach-Object { 'y' }) -join "`r`n") -Encoding ascii
    cmd /c "`"$sdkmanager`" --sdk_root=`"$sdk`" --licenses < `"$yes`"" | Out-Null
} else {
    Write-Host '>> Lee y acepta las licencias del Android SDK (escribe y):'
    & $sdkmanager --sdk_root=$sdk --licenses
}
Write-Host '>> Instalando platform-tools, plataforma 35 y build-tools 35.0.0...'
& $sdkmanager --sdk_root=$sdk 'platform-tools' 'platforms;android-35' 'build-tools;35.0.0'

Write-Host ''
Write-Host 'Listo. Verificación:'
& "$jdkDir\bin\java.exe" -version
& (Join-Path $sdk 'platform-tools\adb.exe') version

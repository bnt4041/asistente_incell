# Carga el entorno de desarrollo Android en la sesión actual (no toca el PATH global).
#   . .\tools\env.ps1
$env:JAVA_HOME    = Join-Path $env:LOCALAPPDATA 'Programs\jdk-17'
$env:ANDROID_HOME = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
$env:Path = "$env:JAVA_HOME\bin;$env:ANDROID_HOME\platform-tools;$env:ANDROID_HOME\cmdline-tools\latest\bin;$env:Path"
Write-Host "JAVA_HOME=$env:JAVA_HOME"
Write-Host "ANDROID_HOME=$env:ANDROID_HOME"

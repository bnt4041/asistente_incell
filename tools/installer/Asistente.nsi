; Instalador de Windows con NSIS (se compila también desde Linux: makensis).
;   makensis -DVERSION=0.5.9 -DDIST=/ruta/dist/Asistente -DOUT=/ruta/Asistente-0.5.9-setup.exe tools/installer/Asistente.nsi
; Instala por usuario (sin administrador) en %LOCALAPPDATA%\Programs\Asistente. Los datos del asistente viven
; fuera de esa carpeta y no se tocan al actualizar ni al desinstalar.
Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!ifndef DIST
  !define DIST "..\..\dist\Asistente"
!endif
!ifndef OUT
  !define OUT "..\..\dist\Asistente-${VERSION}-setup.exe"
!endif

Name "Asistente"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\Asistente"
InstallDirRegKey HKCU "Software\Asistente" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "Asistente ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=3082 "ProductName" "Asistente"
VIAddVersionKey /LANG=3082 "CompanyName" "Pirueta"
VIAddVersionKey /LANG=3082 "FileDescription" "Instalador de Asistente"
VIAddVersionKey /LANG=3082 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=3082 "LegalCopyright" "Apache-2.0"

!define MUI_ICON "..\..\server\assets\icon.ico"
!define MUI_UNICON "..\..\server\assets\icon.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\Asistente.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Abrir Asistente"
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Iniciar Asistente con Windows"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION AutoStart

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Spanish"

Function AutoStart
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Asistente" '"$INSTDIR\Asistente.exe"'
FunctionEnd

Section "Asistente"
  ; Si ya está en marcha (actualización), se cierra para poder sustituir los ficheros.
  nsExec::Exec 'taskkill /F /IM Asistente.exe'
  Sleep 800
  SetOutPath "$INSTDIR"
  File /r "${DIST}\*.*"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  CreateDirectory "$SMPROGRAMS\Asistente"
  CreateShortcut "$SMPROGRAMS\Asistente\Asistente.lnk" "$INSTDIR\Asistente.exe"
  CreateShortcut "$SMPROGRAMS\Asistente\Desinstalar Asistente.lnk" "$INSTDIR\Desinstalar.exe"
  WriteRegStr HKCU "Software\Asistente" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Asistente" "DisplayName" "Asistente"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Asistente" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Asistente" "Publisher" "Pirueta"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Asistente" "DisplayIcon" "$INSTDIR\Asistente.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Asistente" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Asistente" "NoModify" 1
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /F /IM Asistente.exe'
  Sleep 800
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Asistente"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Asistente"
  DeleteRegKey HKCU "Software\Asistente"
  RMDir /r "$SMPROGRAMS\Asistente"
  RMDir /r "$INSTDIR"
SectionEnd

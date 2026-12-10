; Instalador de Windows (Inno Setup 6). Se compila desde CI:
;   $env:APP_VERSION="0.5.9"; $env:DIST="dist\Asistente"; iscc tools\installer\Asistente.iss
; Instala por usuario (sin administrador) en %LOCALAPPDATA%\Programs\Asistente.
; Los datos y secretos del asistente viven fuera de esa carpeta y no se tocan al actualizar ni al desinstalar.
#define AppVersion GetEnv("APP_VERSION")
#define Dist GetEnv("DIST")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif
#if Dist == ""
  #define Dist "..\..\dist\Asistente"
#endif

[Setup]
AppId={{B7A0C5E2-6F43-4C0B-9E55-5D1E7A3F9A21}
AppName=Asistente
AppVersion={#AppVersion}
AppPublisher=Pirueta
AppPublisherURL=https://dash.pirueta.online
AppSupportURL=https://github.com/bnt4041/asistente_incell
DefaultDirName={autopf}\Asistente
DefaultGroupName=Asistente
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputBaseFilename=Asistente-{#AppVersion}-setup
OutputDir=..\..\dist
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\..\server\assets\icon.ico
UninstallDisplayIcon={app}\Asistente.exe
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no
DisableProgramGroupPage=yes
ShowLanguageDialog=no
LanguageDetectionMethod=none

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "startup"; Description: "Iniciar Asistente con Windows"; Flags: unchecked
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; Flags: unchecked

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion createallsubdirs

[Icons]
Name: "{group}\Asistente"; Filename: "{app}\Asistente.exe"
Name: "{group}\Desinstalar Asistente"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Asistente"; Filename: "{app}\Asistente.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Asistente"; \
  ValueData: """{app}\Asistente.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\Asistente.exe"; Description: "Abrir Asistente"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM Asistente.exe"; Flags: runhidden; RunOnceId: "StopAsistente"

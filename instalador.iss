; Instalador de ATLAS·MÁSTER (Inno Setup 6). Se compila desde construir.bat.
#define AppNombre "ATLAS·MÁSTER"
; La versión llega desde construir.bat o GitHub Actions: ISCC /DAppVersion=1.0.2
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppExe "AtlasMaster.exe"

[Setup]
AppId={{87B61F2A-8879-4C17-B289-5F90B54AD664}
AppName={#AppNombre}
AppVersion={#AppVersion}
AppVerName={#AppNombre} {#AppVersion}
AppPublisher=Fredy Leonardo Martínez Rodríguez
AppCopyright=Desarrollada por Fredy Leonardo Martínez Rodríguez - 2026
DefaultDirName={localappdata}\Programs\AtlasMaster
DefaultGroupName={#AppNombre}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=salida
OutputBaseFilename=AtlasMaster-Instalador-{#AppVersion}
SetupIconFile=recursos\atlas.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppNombre}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[InstallDelete]
; Quita los archivos internos de la versión anterior antes de copiar los nuevos.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\AtlasMaster\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppNombre}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppNombre}"; Filename: "{app}\{#AppExe}"; Tasks: escritorio

[Run]
Filename: "{app}\{#AppExe}"; Description: "Abrir {#AppNombre}"; Flags: nowait postinstall skipifsilent
; Tras una actualización desde la app (modo silencioso) la vuelve a abrir.
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent

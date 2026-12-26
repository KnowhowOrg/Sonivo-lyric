#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6F1D3C52-8B0E-4E55-9C61-5A7D2B9E4F10}
AppName=Sonivo Lyrics
AppVersion={#AppVersion}
AppPublisher=Knowhow
DefaultDirName={autopf}\Sonivo Lyrics
DefaultGroupName=Sonivo Lyrics
PrivilegesRequired=lowest
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\release
OutputBaseFilename=SonivoLyrics-{#AppVersion}-Windows-Setup
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\SonivoLyrics.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\SonivoLyrics\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Sonivo Lyrics"; Filename: "{app}\SonivoLyrics.exe"
Name: "{autodesktop}\Sonivo Lyrics"; Filename: "{app}\SonivoLyrics.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SonivoLyrics.exe"; Description: "Open Sonivo Lyrics"; Flags: nowait postinstall skipifsilent

[Registry]
; remove the start-at-login entry on uninstall
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Sonivo Lyrics"; Flags: dontcreatekey uninsdeletevalue

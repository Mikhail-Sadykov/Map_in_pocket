; Установщик MIP (Map in Pocket)
; Собирать после PyInstaller: сначала dist\MIP.exe, потом этот скрипт.
;
; Требуется Inno Setup 7: https://jrsoftware.org/isdl.php
; Запуск: правый клик по файлу → Compile (или ISCC.exe installer.iss)
;
; Версию можно передать снаружи:  ISCC.exe /DAppVersion=1.0.1 installer.iss

#define AppName        "MIP"
#define AppFullName    "MIP - Map in Pocket"
#ifndef AppVersion
  #define AppVersion   "1.1.1"
#endif
#define AppPublisher   "Mikhail"
#define AppExeName     "MIP.exe"

[Setup]
AppId={{8F3A1C42-5D7E-4B29-9A16-2E4F7C8D3B15}
AppName={#AppFullName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\Map in Pocket
DefaultGroupName=Map in Pocket
; Не брать папку прошлой установки: иначе обновление снова встанет в старую.
UsePreviousAppDir=no
UsePreviousGroup=no
; Иконка установщика и запись в «Программы и компоненты».
SetupIconFile=ui\icons\mip.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppFullName}
; Куда положить готовый установщик.
OutputDir=installer
OutputBaseFilename=MIP-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Страница приветствия показывает название вместе с версией.
DisableWelcomePage=no
; Установка в Program Files требует прав администратора.
PrivilegesRequired=admin
; 64-битная сборка.
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
; Qt WebEngine не работает на Windows 7/8.
MinVersion=10.0
; Корректно закрыть работающую программу при обновлении/удалении.
CloseApplications=yes
RestartApplications=no
; Свойства файла setup.exe.
VersionInfoVersion={#AppVersion}
VersionInfoCompany={#AppPublisher}
VersionInfoProductName={#AppFullName}
VersionInfoDescription={#AppFullName} Setup

[Languages]
; Языки МАСТЕРА УСТАНОВКИ (не самой программы — её локализация отдельно).
; Все .isl идут в комплекте Inno Setup. Казахского там нет.
Name: "russian";    MessagesFile: "compiler:Languages\Russian.isl"
Name: "english";    MessagesFile: "compiler:Default.isl"
Name: "ukrainian";  MessagesFile: "compiler:Languages\Ukrainian.isl"

[Tasks]
; Галочка «Создать ярлык на рабочем столе» — ВКЛЮЧЕНА по умолчанию.
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; \
    GroupDescription: "{cm:AdditionalIcons}"

[Files]
; Всё содержимое сборки PyInstaller.
Source: "dist\{#AppExeName}"; DestDir: "{app}"; Flags: ignoreversion
; Если собирали в режиме папки (--onedir), раскомментируй строку ниже
; и закомментируй строку выше:
; Source: "dist\MIP\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppFullName}"; Filename: "{app}\{#AppExeName}"; \
    IconFilename: "{app}\{#AppExeName}"
Name: "{group}\{cm:UninstallProgram,{#AppFullName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; \
    IconFilename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
; Предложить запустить после установки.
Filename: "{app}\{#AppExeName}"; \
    Description: "{cm:LaunchProgram,{#AppFullName}}"; \
    Flags: nowait postinstall skipifsilent

[Code]
// Кэш тайлов может весить гигабайты — спрашиваем, а не сносим молча.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  CachePath: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    CachePath := ExpandConstant('{localappdata}\{#AppName}');
    if DirExists(CachePath) then
    begin
      if MsgBox('Удалить кэш скачанных тайлов?' + #13#10 +
                'Ваши сохранённые карты в «Документы\MIP» затронуты не будут.',
                mbConfirmation, MB_YESNO) = IDYES then
        DelTree(CachePath, True, True, True);
    end;
  end;
end;

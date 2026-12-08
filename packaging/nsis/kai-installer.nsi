Unicode True
!include "MUI2.nsh"

!ifndef VERSION
  !define VERSION "1.2.0"
!endif
!ifndef SOURCE_DIR
  !define SOURCE_DIR "..\..\release"
!endif
!ifndef OUT_FILE
  !define OUT_FILE "..\..\release\KAI-Setup-Windows-x64.exe"
!endif
!ifndef ICON_FILE
  !define ICON_FILE "..\..\src-tauri\icons\icon.ico"
!endif

Name "KAI Desktop"
OutFile "${OUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\KAI"
InstallDirRegKey HKCU "Software\KAI" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ICON "${ICON_FILE}"
!define MUI_UNICON "${ICON_FILE}"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\kai-desktop.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Launch KAI Desktop"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

Section "Install"
  SetOutPath "$INSTDIR"
  nsExec::ExecToStack 'taskkill /F /IM kai-desktop.exe /T'
  Pop $0
  Pop $1

  File "${SOURCE_DIR}\kai-desktop.exe"
  File /nonfatal "${SOURCE_DIR}\WebView2Loader.dll"
  File /nonfatal "${SOURCE_DIR}\README.md"
  File /nonfatal "${SOURCE_DIR}\LICENSE"

  SetOutPath "$INSTDIR\backend"
  File /r "${SOURCE_DIR}\backend\*.*"

  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\KAI"
  CreateShortcut "$SMPROGRAMS\KAI\KAI.lnk" "$INSTDIR\kai-desktop.exe" "" "$INSTDIR\kai-desktop.exe" 0
  CreateShortcut "$SMPROGRAMS\KAI\Uninstall KAI.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\KAI.lnk" "$INSTDIR\kai-desktop.exe" "" "$INSTDIR\kai-desktop.exe" 0

  WriteRegStr HKCU "Software\KAI" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\KAI" "DisplayName" "KAI Desktop"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\KAI" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\KAI" "DisplayIcon" "$INSTDIR\kai-desktop.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\KAI" "Publisher" "Ansh Limbani"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\KAI" "DisplayVersion" "${VERSION}"
SectionEnd

Section "Uninstall"
  nsExec::ExecToStack 'taskkill /F /IM kai-desktop.exe /T'
  Pop $0
  Pop $1
  Delete "$DESKTOP\KAI.lnk"
  RMDir /r "$SMPROGRAMS\KAI"
  RMDir /r "$INSTDIR\backend"
  Delete "$INSTDIR\kai-desktop.exe"
  Delete "$INSTDIR\WebView2Loader.dll"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "Software\KAI"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\KAI"
SectionEnd

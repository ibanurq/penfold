; Penfold's installer for Windows: for the user who runs it, without administrator rights.
;
; build-installer.sh runs it with NSIS, telling it:
;   FOLDER    the folder with Penfold.exe and all it needs (penfold.spec)
;   PREPARED  the folder with the icons, the picture and the version (prepare.py)
;   OUTPUT    the installer to write
;
; Penfold goes to one folder, always the same, so that it is known what is in it: everything in "app" is Penfold's, and
; is replaced or deleted whole. What the user has in Penfold (settings, history, languages downloaded) is elsewhere, and
; stays when it is uninstalled.

Unicode true
SetCompressor /SOLID lzma
SetCompressorDictSize 64

!include LogicLib.nsh
!include MUI2.nsh
!include WinVer.nsh
!include x64.nsh
!include "${PREPARED}\values.nsh"

!define WEBSITE "https://github.com/ibanurq/penfold"
; The type Penfold gives to the PDF documents it opens.
!define DOCUMENT "Penfold.PDF"
!define DOCUMENT_KEY "Software\Classes\${DOCUMENT}"
!define EXTENSION_KEY "Software\Classes\.pdf"
!define OPEN_WITH_KEY "${EXTENSION_KEY}\OpenWithProgids"
!define APPLICATION_KEY "Software\Penfold"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Penfold"

Name "Penfold"
OutFile "${OUTPUT}"
RequestExecutionLevel user
ManifestDPIAware true
ManifestSupportedOS Win10
BrandingText "Penfold ${VERSION}"

VIProductVersion "${VERSION_NUMBERS}"
VIAddVersionKey /LANG=0 "ProductName" "Penfold"
VIAddVersionKey /LANG=0 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=0 "FileDescription" "Penfold"
VIAddVersionKey /LANG=0 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=0 "CompanyName" "ibanurq"
VIAddVersionKey /LANG=0 "LegalCopyright" "© 2026 ibanurq"

; The pages: welcome, installing, and the end, which offers to open Penfold.
!define MUI_ICON "${PREPARED}\penfold.ico"
!define MUI_UNICON "${PREPARED}\penfold.ico"
; At the left of the welcome and of the end, in place of NSIS' own.
!define MUI_WELCOMEFINISHPAGE_BITMAP "${PREPARED}\picture.bmp"
!define MUI_WELCOMEPAGE_TITLE "$(WELCOME_TITLE)"
!define MUI_WELCOMEPAGE_TEXT "$(WELCOME_TEXT)"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\app\Penfold.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

; In the language of Windows; in English, the first one, if it is another.
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Spanish"

LangString WELCOME_TITLE ${LANG_ENGLISH} "Install Penfold ${VERSION}"
LangString WELCOME_TITLE ${LANG_SPANISH} "Instalar Penfold ${VERSION}"
LangString WELCOME_TEXT ${LANG_ENGLISH} "Penfold will be installed for you only: no administrator rights are needed.$\r$\n$\r$\nIt will be offered to open your PDF documents. The application that opens them now will not change."
LangString WELCOME_TEXT ${LANG_SPANISH} "Penfold se instalará solo para ti: no hacen falta permisos de administrador.$\r$\n$\r$\nAparecerá entre las aplicaciones para abrir tus documentos PDF. La aplicación con la que se abren ahora no cambiará."
LangString DOCUMENT_NAME ${LANG_ENGLISH} "PDF Document"
LangString DOCUMENT_NAME ${LANG_SPANISH} "Documento PDF"
LangString DESCRIPTION ${LANG_ENGLISH} "Read, annotate and organize your PDFs"
LangString DESCRIPTION ${LANG_SPANISH} "Lee, anota y organiza tus PDF"
LangString STILL_OPEN ${LANG_ENGLISH} "Penfold is open. Close it and try again."
LangString STILL_OPEN ${LANG_SPANISH} "Penfold está abierto. Ciérralo y vuelve a intentarlo."
LangString OLD_WINDOWS ${LANG_ENGLISH} "Penfold needs Windows 10 or later, 64-bit."
LangString OLD_WINDOWS ${LANG_SPANISH} "Penfold necesita Windows 10 o posterior, de 64 bits."

; Take the Penfold installed out of its place, to "old". Windows does not let a folder be moved while something in it is
; in use: if Penfold is open, nothing has been changed yet. It is tried for a while, as the bus Penfold starts ends some
; seconds after it.
!macro MOVE_AWAY
  Push $0
  RMDir /r "$INSTDIR\old"
  ${If} ${FileExists} "$INSTDIR\app\*.*"
    move_away_again:
    StrCpy $0 0
    ${Do}
      ClearErrors
      Rename "$INSTDIR\app" "$INSTDIR\old"
      ${IfNot} ${Errors}
        ${ExitDo}
      ${EndIf}
      Sleep 500
      IntOp $0 $0 + 1
    ${LoopUntil} $0 >= 12
    ${If} ${FileExists} "$INSTDIR\app\*.*"
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(STILL_OPEN)" /SD IDCANCEL IDRETRY move_away_again
      SetErrorLevel 2
      Quit
    ${EndIf}
  ${EndIf}
  Pop $0
!macroend

; Tell Windows that the applications for the types of file have changed (SHCNE_ASSOCCHANGED, with SHCNF_FLUSH).
!macro TELL_WINDOWS
  System::Call "shell32::SHChangeNotify(i 0x08000000, i 0x1000, p 0, p 0)"
!macroend

Function .onInit
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\Penfold"
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "$(OLD_WINDOWS)" /SD IDOK
    SetErrorLevel 1
    Quit
  ${EndIf}
FunctionEnd

; The version there was, back in its place.
Function .onInstFailed
  ${If} ${FileExists} "$INSTDIR\old\*.*"
    SetOutPath "$TEMP"
    RMDir /r "$INSTDIR\app"
    Rename "$INSTDIR\old" "$INSTDIR\app"
  ${EndIf}
FunctionEnd

Section "Penfold" PENFOLD
  !insertmacro MOVE_AWAY
  SetOutPath "$INSTDIR\app"
  File /r /x "penfold-check.exe" "${FOLDER}\*"
  File "${PREPARED}\document.ico"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; The shortcut starts Penfold in the current folder: the user's own, not Penfold's, which could not be replaced
  ; while a program Penfold started in it is open.
  SetOutPath "$PROFILE"
  RMDir /r "$INSTDIR\old"
  CreateShortcut "$SMPROGRAMS\Penfold.lnk" "$INSTDIR\app\Penfold.exe" "" "" "" "" "" "$(DESCRIPTION)"

  ; The type of the PDF documents opened with Penfold: their name, their icon and how to open them.
  WriteRegStr HKCU "${DOCUMENT_KEY}" "" "$(DOCUMENT_NAME)"
  WriteRegStr HKCU "${DOCUMENT_KEY}\DefaultIcon" "" "$INSTDIR\app\document.ico"
  WriteRegStr HKCU "${DOCUMENT_KEY}\shell\open\command" "" '"$INSTDIR\app\Penfold.exe" "%1"'
  ; Penfold among the applications that open PDF documents ("Open with"), and among those to choose as the default one
  ; in Windows' Settings. Never as the default one: only the user chooses it.
  WriteRegStr HKCU "${OPEN_WITH_KEY}" "${DOCUMENT}" ""
  WriteRegStr HKCU "${APPLICATION_KEY}\Capabilities" "ApplicationName" "Penfold"
  WriteRegStr HKCU "${APPLICATION_KEY}\Capabilities" "ApplicationDescription" "$(DESCRIPTION)"
  WriteRegStr HKCU "${APPLICATION_KEY}\Capabilities\FileAssociations" ".pdf" "${DOCUMENT}"
  WriteRegStr HKCU "Software\RegisteredApplications" "Penfold" "${APPLICATION_KEY}\Capabilities"

  ; Among the applications installed, in Windows' Settings.
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "Penfold"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\app\Penfold.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "ibanurq"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "URLInfoAbout" "${WEBSITE}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  SectionGetSize ${PENFOLD} $0
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" $0
  !insertmacro TELL_WINDOWS
SectionEnd

Function un.onInit
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\Penfold"
FunctionEnd

Section "Uninstall"
  !insertmacro MOVE_AWAY
  SetOutPath "$TEMP"
  RMDir /r "$INSTDIR\old"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\Penfold.lnk"

  DeleteRegKey HKCU "${DOCUMENT_KEY}"
  DeleteRegValue HKCU "${OPEN_WITH_KEY}" "${DOCUMENT}"
  DeleteRegKey /ifempty HKCU "${OPEN_WITH_KEY}"
  DeleteRegKey /ifempty HKCU "${EXTENSION_KEY}"
  DeleteRegValue HKCU "Software\RegisteredApplications" "Penfold"
  DeleteRegKey HKCU "${APPLICATION_KEY}"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  !insertmacro TELL_WINDOWS
SectionEnd

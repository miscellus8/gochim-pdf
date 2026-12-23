; 고침 PDF 설치 파일. build.bat이 버전(VER)을 넘겨 만든다.
; 관리자 권한 없이 현재 사용자에게 설치한다. 쓰기 가능한 폴더라 프로그램의 자동 업데이트도 그대로 된다.
Unicode true
!ifndef VER
  !error "VER가 필요합니다. build.bat으로 만들어 주세요."
!endif
!ifndef SRC
  !define SRC "고침 PDF"
!endif
!ifndef OUT
  !define OUT "GochimPDF-Setup-${VER}.exe"
!endif
!define APP "고침 PDF"
!define EXE "${APP}.exe"
!ifndef DATA
  !define DATA "${APP}"         ; 설정·서명이 든 폴더 이름
!endif
!ifndef OLD
  !define OLD "EZ PDF Editor"    ; 이름을 바꾸기 전의 프로그램. 설치되어 있으면 새 이름으로 바꾼다
!endif
!ifndef OLDKEY
  !define OLDKEY "EZPDFEditor"
!endif
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\GochimPDF"

!include MUI2.nsh
!include x64.nsh
!include WinVer.nsh
!include FileFunc.nsh
!include LogicLib.nsh
!include nsDialogs.nsh

Name "${APP}"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
InstallDirRegKey HKCU "${UNKEY}" "InstallLocation"
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor /SOLID lzma
SetCompressorDictSize 32
BrandingText "${APP} ${VER}"
VIProductVersion "${VER}.0.0"
VIAddVersionKey /LANG=1042 "ProductName" "${APP}"
VIAddVersionKey /LANG=1042 "FileDescription" "${APP} 설치"
VIAddVersionKey /LANG=1042 "FileVersion" "${VER}"
VIAddVersionKey /LANG=1042 "ProductVersion" "${VER}"
VIAddVersionKey /LANG=1042 "LegalCopyright" "AGPL-3.0"

!define MUI_ICON "src\assets\app.ico"
!define MUI_UNICON "src\assets\app.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "tools\setup\382x772.bmp"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${APP} ${VER} 설치"
!define MUI_WELCOMEPAGE_TEXT "이 PC에 ${APP}를 설치합니다.$\r$\n$\r$\n관리자 권한 및 다른 프로그램을 필요로 하지 않습니다.$\r$\n$\r$\n계속하려면 '다음'을 누르세요."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW WelcomeShow
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "${APP} 실행"
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_SHOWREADME_TEXT "바탕 화면에 바로가기 만들기"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION DesktopLink
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishShow
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
ReserveFile "tools\setup\*.bmp"
!insertmacro MUI_LANGUAGE "Korean"
SetFont /LANG=1042 "Malgun Gothic" 9

; 실행 중이면 exe에 쓸 수 없다. 저장하지 않은 문서가 있을 수 있으므로 강제로 닫지 않고 기다린다.
!macro WAIT_CLOSED un
Function ${un}WaitClosed
  again:
  IfFileExists "$INSTDIR\${EXE}" 0 done
  ClearErrors
  FileOpen $0 "$INSTDIR\${EXE}" a
  IfErrors busy
  FileClose $0
  Goto done
  busy:
  MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${APP}가 실행 중입니다. 문서를 저장하고 프로그램을 닫은 뒤 '다시 시도'를 눌러 주세요." /SD IDCANCEL IDRETRY again
  SetErrorLevel 1
  Abort
  done:
FunctionEnd
!macroend
!insertmacro WAIT_CLOSED ""
!insertmacro WAIT_CLOSED "un."

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "${APP}는 64비트 윈도우 10 또는 11에서 쓸 수 있습니다." /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
  InitPluginsDir
  File "/oname=$PLUGINSDIR\191x362.bmp" "tools\setup\191x362.bmp"
  File "/oname=$PLUGINSDIR\245x483.bmp" "tools\setup\245x483.bmp"
  File "/oname=$PLUGINSDIR\273x603.bmp" "tools\setup\273x603.bmp"
  File "/oname=$PLUGINSDIR\327x724.bmp" "tools\setup\327x724.bmp"
  File "/oname=$PLUGINSDIR\382x772.bmp" "tools\setup\382x772.bmp"
FunctionEnd

Function DesktopLink
  CreateShortCut "$DESKTOP\${APP}.lnk" "$INSTDIR\${EXE}"
FunctionEnd

; 그림을 늘리거나 줄이면 흐려지므로, 화면 배율마다 미리 그려 둔 것 가운데 크기가 맞는 것을 그대로 넣는다.
!macro SHARP_IMAGE CTL BMP
  System::Call '*(i, i, i, i) p .r0'
  System::Call 'user32::GetClientRect(p ${CTL}, p r0)'
  System::Call '*$0(i, i, i .r1, i .r2)'
  System::Free $0
  !insertmacro SHARP_TRY ${CTL} ${BMP} 191 362
  !insertmacro SHARP_TRY ${CTL} ${BMP} 245 483
  !insertmacro SHARP_TRY ${CTL} ${BMP} 273 603
  !insertmacro SHARP_TRY ${CTL} ${BMP} 327 724
  !insertmacro SHARP_TRY ${CTL} ${BMP} 382 772
!macroend
!macro SHARP_TRY CTL BMP W H
  IntOp $3 $1 - ${W}
  IntOp $4 $2 - ${H}
  ${If} $3 >= -2
  ${AndIf} $3 <= 2
  ${AndIf} $4 >= -2
  ${AndIf} $4 <= 2
    ${NSD_FreeImage} ${BMP}
    ${NSD_SetImage} ${CTL} "$PLUGINSDIR\${W}x${H}.bmp" ${BMP}
  ${EndIf}
!macroend

Function WelcomeShow
  !insertmacro SHARP_IMAGE $mui.WelcomePage.Image $mui.WelcomePage.Image.Bitmap
FunctionEnd

; 창 안에서의 자리: $5 왼쪽, $6 위, $7 너비, $8 높이
!macro WHERE CTL
  System::Call '*(i, i, i, i) p .r0'
  System::Call 'user32::GetWindowRect(p ${CTL}, p r0)'
  System::Call 'user32::MapWindowPoints(p 0, p $mui.FinishPage, p r0, i 2)'
  System::Call '*$0(i .r5, i .r6, i .r7, i .r8)'
  System::Free $0
  IntOp $7 $7 - $5
  IntOp $8 $8 - $6
!macroend
!macro PLACE CTL Y H
  System::Call 'user32::SetWindowPos(p ${CTL}, p 0, i $5, i ${Y}, i $7, i ${H}, i 0x14)'
!macroend

Function FinishShow
  !insertmacro SHARP_IMAGE $mui.FinishPage.Image $mui.FinishPage.Image.Bitmap
  ; 체크 상자 높이($8)를 기준으로 자리를 다시 잡는다. 대화상자 단위로 두면 배율에 따라 간격이 1픽셀씩 어긋난다.
  !insertmacro WHERE $mui.FinishPage.Text
  StrCpy $R1 $6
  !insertmacro WHERE $mui.FinishPage.Run
  IntOp $R0 $8 * 11
  IntOp $R0 $R0 / 10
  IntOp $R1 $R1 - $R0
  IntOp $R0 $8 * 3
  !insertmacro PLACE $mui.FinishPage.Text $R1 $R0
  IntOp $R1 $6 - $8
  IntOp $R1 $R1 - $8
  IntOp $R2 $8 * 8
  IntOp $R2 $R2 / 5                       ; 항목 사이의 간격
  !insertmacro PLACE $mui.FinishPage.Run $R1 $8
  IntOp $R1 $R1 + $R2
  !insertmacro PLACE $mui.FinishPage.ShowReadme $R1 $8
FunctionEnd

; 예전 이름으로 설치한 것을 지운다. 설정과 서명은 남고, 새 프로그램이 처음 켜질 때 이어받는다.
Function RemoveOld
  ReadRegStr $1 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${OLDKEY}" "InstallLocation"
  ${If} $1 == ""
    StrCpy $1 "$LOCALAPPDATA\Programs\${OLD}"
  ${EndIf}
  IfFileExists "$1\Uninstall.exe" 0 none
  IfFileExists "$1\EZ PDF Editor.exe" 0 none
  StrCpy $2 "$DESKTOP\${OLD}.lnk"
  IfFileExists $2 0 +2
  Call DesktopLink
  again:
  ExecWait '"$1\Uninstall.exe" /S _?=$1'
  IfFileExists "$1\EZ PDF Editor.exe" 0 clean
  MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "예전 이름의 프로그램(${OLD})이 실행 중입니다. 문서를 저장하고 닫은 뒤 '다시 시도'를 누르면 새 이름으로 바꿉니다." /SD IDCANCEL IDRETRY again
  Goto none
  clean:
  Delete "$1\Uninstall.exe"
  RMDir "$1"
  none:
FunctionEnd

Section "프로그램"
  Call WaitClosed
  RMDir /r "$INSTDIR\_internal"         ; 예전 버전의 파일이 섞이지 않게 먼저 지운다
  SetOutPath "$INSTDIR"
  File /r "${SRC}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortCut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${EXE}"      ; 시작 메뉴의 앱 목록과 검색에 나오게 한다
  ; 버전은 적지 않는다. 프로그램이 스스로 업데이트하면 여기 적은 값과 달라진다.
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "miscellus8"
  WriteRegStr HKCU "${UNKEY}" "URLInfoAbout" "https://github.com/miscellus8/gochim-pdf"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" "$0"
  Call RemoveOld
SectionEnd

Section "Uninstall"
  Call un.WaitClosed
  ; 사용자가 고른 폴더에 다른 파일이 있을 수 있으므로 설치한 것만 지운다
  Delete "$INSTDIR\${EXE}"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR.update"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  DeleteRegKey HKCU "${UNKEY}"
  ; 연결 프로그램과 우클릭 메뉴는 이 폴더의 프로그램이 등록한 것일 때만 지운다
  ReadRegStr $0 HKCU "Software\Classes\GochimPDF.Document\shell\open\command" ""
  ${If} $0 == '"$INSTDIR\${EXE}" "%1"'
    DeleteRegKey HKCU "Software\Classes\GochimPDF.Document"
    DeleteRegKey HKCU "Software\Classes\Applications\${EXE}"
    DeleteRegKey HKCU "Software\Classes\SystemFileAssociations\.pdf\shell\GochimPDF"
    DeleteRegKey HKCU "Software\GochimPDF"
    DeleteRegValue HKCU "Software\Classes\.pdf\OpenWithProgids" "GochimPDF.Document"
    DeleteRegValue HKCU "Software\RegisteredApplications" "GochimPDF"
    System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  ${EndIf}
  IfFileExists "$LOCALAPPDATA\${DATA}\*.*" 0 keep
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "설정, 저장한 서명·도장, 최근 문서 기록도 지울까요?$\r$\n$\r$\n다시 설치할 계획이면 '아니요'를 누르세요." /SD IDNO IDNO keep
  RMDir /r "$LOCALAPPDATA\${DATA}"
  keep:
SectionEnd

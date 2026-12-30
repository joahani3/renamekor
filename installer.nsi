; renamekor NSIS 설치 스크립트
; NSIS 3.x 이상 필요: https://nsis.sourceforge.io/Download

Unicode True

!define APP_NAME      "개인정보 익명화 도구"
!define APP_EXE       "renamekor.exe"
; [수정] 버전을 올릴 때 version_info.txt, app.py 창 제목, build.ps1 도 함께
!define APP_VERSION   "1.0.0"
!define APP_DIR       "renamekor"
!define PUBLISHER     ""
!define INSTALL_KEY   "Software\Microsoft\Windows\CurrentVersion\Uninstall\renamekor"

Name "${APP_NAME} ${APP_VERSION}"
OutFile "renamekor_v${APP_VERSION}_setup.exe"
InstallDir "$PROGRAMFILES64\${APP_DIR}"
InstallDirRegKey HKLM "${INSTALL_KEY}" "InstallLocation"
RequestExecutionLevel admin
SetCompressor /SOLID lzma

; 모던 UI
!include "MUI2.nsh"

!define MUI_ICON "icon.ico"
!define MUI_UNICON "icon.ico"
!define MUI_WELCOMEPAGE_TITLE "${APP_NAME} ${APP_VERSION} 설치 마법사"
!define MUI_WELCOMEPAGE_TEXT "한글 HWP/PDF 파일의 개인정보(이름, 주민번호, 주소)를 일괄 익명화하는 도구입니다.$\r$\n$\r$\n계속하려면 [다음]을 클릭하세요."
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "${APP_NAME} 실행"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Korean"

; ─── 설치 ───
Section "MainSection" SEC01
    SetOutPath "$INSTDIR"
    File /r "dist\renamekor\*.*"

    ; 시작 메뉴 바로가기
    CreateDirectory "$SMPROGRAMS\${APP_NAME}"
    CreateShortCut  "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"    "$INSTDIR\${APP_EXE}"
    CreateShortCut  "$SMPROGRAMS\${APP_NAME}\제거.lnk"           "$INSTDIR\uninstall.exe"

    ; 바탕화면 바로가기
    CreateShortCut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}"

    ; 레지스트리 (프로그램 추가/제거)
    WriteRegStr   HKLM "${INSTALL_KEY}" "DisplayName"      "${APP_NAME}"
    WriteRegStr   HKLM "${INSTALL_KEY}" "DisplayVersion"   "${APP_VERSION}"
    WriteRegStr   HKLM "${INSTALL_KEY}" "Publisher"        "${PUBLISHER}"
    WriteRegStr   HKLM "${INSTALL_KEY}" "InstallLocation"  "$INSTDIR"
    WriteRegStr   HKLM "${INSTALL_KEY}" "UninstallString"  "$INSTDIR\uninstall.exe"
    WriteRegDWORD HKLM "${INSTALL_KEY}" "NoModify"         1
    WriteRegDWORD HKLM "${INSTALL_KEY}" "NoRepair"         1

    WriteUninstaller "$INSTDIR\uninstall.exe"
SectionEnd

; ─── 제거 ───
Section "Uninstall"
    Delete "$INSTDIR\uninstall.exe"
    RMDir /r "$INSTDIR"
    Delete "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"
    Delete "$SMPROGRAMS\${APP_NAME}\제거.lnk"
    RMDir  "$SMPROGRAMS\${APP_NAME}"
    Delete "$DESKTOP\${APP_NAME}.lnk"
    DeleteRegKey HKLM "${INSTALL_KEY}"
SectionEnd

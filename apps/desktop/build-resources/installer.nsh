!macro studioCheckBundle DIR
  ; Only run the maintenance tool embedded in this installer. Never execute
  ; anything from the destination, a profile or a registry entry.
  ClearErrors
  ; The selected folder may not exist yet. The Rust tool validates each component.
  StrCpy $R7 "${DIR}"
  ${If} $R7 == ""
    Goto studioMaintenanceRequired
  ${EndIf}
  nsExec::ExecToStack /TIMEOUT=20000 '"$PLUGINSDIR\zeekagent-preflight.exe" check-studio-install --installation "$R7\."'
  Pop $R8
  Pop $R9
  ${If} $R8 != "0"
    Goto studioMaintenanceRequired
  ${EndIf}
  ${If} $R9 != '{"replaceable":true}'
  ${AndIf} $R9 != '{"replaceable":true}$\n'
  ${AndIf} $R9 != '{"replaceable":true}$\r$\n'
    Goto studioMaintenanceRequired
  ${EndIf}
!macroend

!macro studioCheckRegistration HIVE
  ; Inspect both registrations even if an assisted or silent install switches
  ; scope later. Use the same legacy fallback as electron-builder's uninstaller.
  ReadRegStr $R6 ${HIVE} "${INSTALL_REGISTRY_KEY}" InstallLocation
  ${WordReplace} $R6 '"' "" "+" $R6
  ${If} $R6 == ""
    ReadRegStr $R6 ${HIVE} "${UNINSTALL_REGISTRY_KEY}" UninstallString
    !ifdef UNINSTALL_REGISTRY_KEY_2
      ${If} $R6 == ""
        ReadRegStr $R6 ${HIVE} "${UNINSTALL_REGISTRY_KEY_2}" UninstallString
      ${EndIf}
    !endif
    ${If} $R6 != ""
      StrCpy $R8 $R6 1
      StrCpy $R9 $R6 "" 1
      ${WordReplace} $R9 '"\' "\" "+" $R9
      Push "$R8$R9"
      Call GetInQuotes
      Call GetFileParent
      Pop $R6
      ${If} $R6 == ""
        Goto studioMaintenanceRequired
      ${EndIf}
    ${EndIf}
  ${EndIf}
  ${If} $R6 != ""
  ${AndIf} $R6 != $INSTDIR
    !insertmacro studioCheckBundle "$R6"
  ${EndIf}
!macroend

!macro studioPreflight
  Push $R6
  Push $R7
  Push $R8
  Push $R9
  ; Publish our presence before checking the opposite side. The operating
  ; system retains this non-inheritable handle until this installer exits.
  ; Elevated helpers and the old uninstaller may join the same update.
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Global\dev.zeekagent.studio.ReplacingRuntime.v1") p.R8'
  StrCmp $R8 0 studioMaintenanceRequired
  System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Global\dev.zeekagent.studio.RegisteringRuntime.v1") p.R8 ?e'
  Pop $R9
  ${If} $R8 != 0
  ${OrIf} $R9 != 2
    Goto studioMaintenanceRequired
  ${EndIf}
  InitPluginsDir
  ClearErrors
  File /oname=$PLUGINSDIR\zeekagent-preflight.exe "${PROJECT_DIR}\desktop-resources\core-runtime\zeekagent-migrate.exe"
  IfErrors studioMaintenanceRequired
  !insertmacro studioCheckBundle "$INSTDIR"
  !ifndef BUILD_UNINSTALLER
    !insertmacro studioCheckRegistration HKCU
    !insertmacro studioCheckRegistration HKLM
  !endif
  Pop $R9
  Pop $R8
  Pop $R7
  Pop $R6
  ClearErrors
  Goto studioMaintenanceChecked
  studioMaintenanceRequired:
    MessageBox MB_ICONSTOP|MB_OK "Studio cannot safely replace these program files. Keep this installation and check the offline CoreService migration status." /SD IDOK
    SetErrorLevel 73
    Quit
  studioMaintenanceChecked:
!macroend

!macro customHeader
  ManifestLongPathAware true
  !ifdef PROJECT_DIR
    !ifndef BUILD_UNINSTALLER
      ; This mandatory section runs after directory selection, including /S,
      ; and before electron-builder can invoke the previous uninstaller.
      Section "-Check Studio runtime"
        SectionIn RO
        !insertmacro studioPreflight
      SectionEnd
    !endif
  !else ifdef APP_ID
    !error "Studio requires the project directory to embed its runtime guard."
  !endif
!macroend

!macro customUnInstall
  !insertmacro studioPreflight
!macroend

; PipeStory NSIS hooks (Tauri v2 installerHooks).
; Program files: C:\Program Files\PipeStory (per-machine). Data and settings:
; %LOCALAPPDATA%\PipeStory, never touched unless the user explicitly says so.

!macro NSIS_HOOK_PREINSTALL
  ; an update must not fail on a running collector (files in use)
  IfFileExists "$INSTDIR\pipestory-collector.exe" 0 +2
    nsExec::Exec '"$INSTDIR\pipestory-collector.exe" stop'
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ; Phone companion: let phones on a Private (home) network reach the sync service in
  ; pipestory-app.exe on TCP 47823, without relying on Windows' first-run firewall prompt.
  ; First remove every rule for the exe: a dismissed prompt leaves BLOCK rules, and in
  ; Windows Firewall a block rule wins over an allow rule. Not Public (cafes, hotels) and
  ; not Domain (work networks). Same commands as Settings -> Repair (sync/diag.rs).
  nsExec::Exec 'netsh advfirewall firewall delete rule name=all program="$INSTDIR\pipestory-app.exe"'
  nsExec::Exec 'netsh advfirewall firewall add rule name="PipeStory phone companion" dir=in action=allow program="$INSTDIR\pipestory-app.exe" protocol=TCP localport=47823 profile=private enable=yes description="PipeStory: lets your phone (PipeStory companion app) sync with this PC on your home network."'
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  IfFileExists "$INSTDIR\pipestory-collector.exe" 0 +2
    nsExec::Exec '"$INSTDIR\pipestory-collector.exe" stop'
  ; the phone companion firewall rule (an update's installer adds it again)
  nsExec::Exec 'netsh advfirewall firewall delete rule name="PipeStory phone companion"'
  nsExec::Exec 'netsh advfirewall firewall delete rule name=all program="$INSTDIR\pipestory-app.exe"'
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ; M3: remove what the app registered for the current user: autostart at logon,
  ; the backup morning task and the toast sender name. Not on updates ($UpdateMode
  ; is set by Tauri's template when the installer runs the old uninstaller).
  SetShellVarContext current
  ${If} $UpdateMode <> 1
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "PipeStory"
    DeleteRegKey HKCU "Software\Classes\AppUserModelId\app.pipestory.desktop"
    nsExec::Exec 'schtasks.exe /Delete /TN "PipeStory Morning" /F'
  ${EndIf}
  ; Default (and silent uninstalls/updates): keep the journal.
  ; The question is in Indonesian on Windows set to Indonesian (docs/I18N.md: the
  ; installer's own pages come from Tauri's NSIS template; these are our only strings).
  IfFileExists "$LOCALAPPDATA\PipeStory\*.*" 0 pipestory_done
    Push $0
    Push $1
    System::Call 'kernel32::GetUserDefaultUILanguage() i .r0'
    IntOp $0 $0 & 0x3FF
    StrCpy $1 "Also delete my journal data?$\r$\n$\r$\nThis permanently removes your episodes, stories, settings and recorded activity in:$\r$\n$LOCALAPPDATA\PipeStory$\r$\n$\r$\nChoose No to keep them (recommended)."
    IntCmp $0 0x21 0 +2 +2
      StrCpy $1 "Hapus juga data jurnalku?$\r$\n$\r$\nIni menghapus permanen episode, cerita, pengaturan dan aktivitas yang tercatat di:$\r$\n$LOCALAPPDATA\PipeStory$\r$\n$\r$\nPilih No (Tidak) untuk menyimpannya (disarankan)."
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$1" /SD IDNO IDNO pipestory_keep
      RMDir /r "$LOCALAPPDATA\PipeStory"
  pipestory_keep:
    Pop $1
    Pop $0
  pipestory_done:
  SetShellVarContext all
!macroend

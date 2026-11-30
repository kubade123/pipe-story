; PipeStory NSIS hooks (Tauri v2 installerHooks).
; Program files: C:\Program Files\PipeStory (per-machine). Data and settings:
; %LOCALAPPDATA%\PipeStory, never touched unless the user explicitly says so.

!macro NSIS_HOOK_PREINSTALL
  ; an update must not fail on a running collector (files in use)
  IfFileExists "$INSTDIR\pipestory-collector.exe" 0 +2
    nsExec::Exec '"$INSTDIR\pipestory-collector.exe" stop'
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  IfFileExists "$INSTDIR\pipestory-collector.exe" 0 +2
    nsExec::Exec '"$INSTDIR\pipestory-collector.exe" stop'
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ; Default (and silent uninstalls/updates): keep the journal.
  SetShellVarContext current
  IfFileExists "$LOCALAPPDATA\PipeStory\*.*" 0 pipestory_keep
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also delete my journal data?$\r$\n$\r$\nThis permanently removes your episodes, stories, settings and recorded activity in:$\r$\n$LOCALAPPDATA\PipeStory$\r$\n$\r$\nChoose No to keep them (recommended)." /SD IDNO IDNO pipestory_keep
      RMDir /r "$LOCALAPPDATA\PipeStory"
  pipestory_keep:
  SetShellVarContext all
!macroend

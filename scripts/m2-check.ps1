<#
.SYNOPSIS
  PipeStory M2 check: collect your screen activity, build the day, write the episode, open it in the app.

.DESCRIPTION
  Optional developer tool (the PipeStory app's Health page does the same). Run it from the zip's
  developer-tools folder (pipestory-collector.exe and pipestory.exe sit next to this script):

    powershell -ExecutionPolicy Bypass -File .\m2-check.ps1                 # today: collect now, press Enter when done
    powershell -ExecutionPolicy Bypass -File .\m2-check.ps1 -Start          # start the collector and leave it running
    powershell -ExecutionPolicy Bypass -File .\m2-check.ps1 -Day yesterday  # episode for yesterday's full day
    powershell -ExecutionPolicy Bypass -File .\m2-check.ps1 -Stop           # stop a collector left running
    powershell -ExecutionPolicy Bypass -File .\m2-check.ps1 -LlmOnly        # only check the settings and the LLM
    powershell -ExecutionPolicy Bypass -File .\m2-check.ps1 -Day today -Unattended   # build + write the episode, no questions (CI)

  Everything stays in %LOCALAPPDATA%\PipeStory. With the default local LLM (Ollama) nothing leaves this PC.
#>
[CmdletBinding()]
param(
    [ValidateSet('today', 'yesterday')]
    [string]$Day = 'today',
    [switch]$Start,
    [switch]$Stop,
    [switch]$LlmOnly,
    [switch]$ApproveCloud,
    [switch]$Unattended
)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$collector = Join-Path $here 'pipestory-collector.exe'
$pipeline = Join-Path $here 'pipestory.exe'
$installer = @((Join-Path $here 'PipeStory-setup.exe'), (Join-Path (Split-Path $here -Parent) 'PipeStory-setup.exe')) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $installer) { $installer = Join-Path $here 'PipeStory-setup.exe' }
$dataDir = if ($env:PIPESTORY_HOME) { $env:PIPESTORY_HOME } else { Join-Path $env:LOCALAPPDATA 'PipeStory' }
$toml = Join-Path $dataDir 'pipestory.toml'

function Say([string]$text, [string]$color = 'Gray') { Write-Host $text -ForegroundColor $color }
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
# ---------------------------------------------------------------- helpers --
# Native programs are run through System.Diagnostics.Process, not `& exe 2>&1`:
# in Windows PowerShell 5.1 with $ErrorActionPreference = 'Stop', the first line
# a program writes to stderr becomes a terminating NativeCommandError and hides
# the real message. Here stdout and stderr are read as UTF-8, nothing throws,
# and the exit code decides.

function Invoke-Exe {
    param([string]$Exe, [string[]]$ArgList = @(), [switch]$Live)
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = (@($ArgList) | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ } }) -join ' '
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $psi.StandardOutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $psi.StandardErrorEncoding = New-Object System.Text.UTF8Encoding($false)
    $psi.EnvironmentVariables['PYTHONUNBUFFERED'] = '1'
    try {
        $p = [System.Diagnostics.Process]::Start($psi)
    } catch {
        return [pscustomobject]@{ Code = -1; Out = @(); Err = "Could not start ${Exe}: $($_.Exception.Message)" }
    }
    $errTask = $p.StandardError.ReadToEndAsync()
    $lines = New-Object System.Collections.Generic.List[string]
    while ($null -ne ($line = $p.StandardOutput.ReadLine())) {
        $lines.Add($line)
        if ($Live) { Write-Host "  $line" }
    }
    $p.WaitForExit()
    return [pscustomobject]@{ Code = $p.ExitCode; Out = $lines.ToArray(); Err = $errTask.Result }
}

function Show-Problem($res, [string]$what) {
    Say "$what did not work (exit code $($res.Code))." Red
    $text = (($res.Err -split "`r?`n") + ($(if ($res.Code -ne 0 -and -not $res.Err) { $res.Out } else { @() }))) | Where-Object { $_ -and $_.Trim() }
    foreach ($l in $text) { Say "  $l" Red }
    switch ($res.Code) {
        3 {
            Say "Next step: your settings file has a problem (see above). Open it with:  notepad `"$toml`"" Yellow
            Say '  Fix the line it names, or rename the file to start again with the defaults, then run this script again.' Yellow
        }
        -1 { Say 'Next step: unzip the whole zip into one folder and run the script from there. If Windows blocked the program, see TESTING-M2.md section 2.' Yellow }
        default {
            Say "Next step: please send back this window's text and the file $dataDir\logs\pipeline.log (it holds the technical details)." Yellow
        }
    }
}

foreach ($f in @($collector, $pipeline)) {
    if (-not (Test-Path $f)) {
        Say "Missing $f. Unzip the whole pipestory-m2-windows.zip into one folder and run this script from there." Red
        exit 1
    }
}
Get-ChildItem $here -File | ForEach-Object { try { Unblock-File $_.FullName } catch { } }

# ------------------------------------------------------------------ config --

function Initialize-Config {
    if (Test-Path $toml) { return }
    New-Item -ItemType Directory -Force $dataDir | Out-Null
    $content = @'
# PipeStory settings. Lines starting with # are comments. See TESTING-M2.md.

[profile]
name = ""
role = "data engineer"
city = "Jakarta"
weekly_goal = ""
inside_jokes = []
avoid_topics = []

[llm]
provider = "ollama"
model = "llama3.1:8b"
allow_cloud = false

[narrator]
default_voice = "roast"   # roast | coach | noir
'@
    # UTF-8 *without* BOM: Set-Content -Encoding UTF8 in Windows PowerShell 5.1 adds a BOM.
    [System.IO.File]::WriteAllText($toml, $content, (New-Object System.Text.UTF8Encoding($false)))
    Say "Created your settings file: $toml" Green
    Say '  Open it in Notepad to fill in your name, weekly goal and inside jokes (optional).'
}

# --------------------------------------------------------------------- LLM --

function Test-Llm {
    Say ''
    Say 'Checking your settings file ...' Cyan
    $cfg = Invoke-Exe $pipeline @('config', 'check')
    if ($cfg.Code -ne 0) { Show-Problem $cfg 'Reading pipestory.toml'; return $cfg.Code }
    $cfg.Err -split "`r?`n" | Where-Object { $_ } | ForEach-Object { Say "  $_" Yellow }
    Say '  Settings OK.' Green
    Say ''
    Say 'Checking the storyteller (LLM) ...' Cyan
    $res = Invoke-Exe $pipeline @('llm-check')
    $code = $res.Code
    $res.Out | ForEach-Object { Say "  $_" }
    $line = ($res.Out | Select-Object -First 1) -as [string]
    if ($code -notin 0, 1, 2, 3) { Show-Problem $res 'The LLM check'; return $code }
    switch ($code) {
        0 { Say '  The storyteller is ready.' Green }
        1 {
            if ($line -match 'provider=ollama') {
                Say '  Ollama is not running or not installed.' Yellow
                Say '  1. Install it from https://ollama.com (Download for Windows), then start "Ollama" from the Start menu.'
                Say '  2. In a new PowerShell window run:   ollama pull llama3.1:8b   (about 5 GB, once)'
            } else {
                Say '  The configured LLM service is not reachable. If you use 9router, open http://localhost:20128/dashboard to check it runs.' Yellow
            }
            Say '  Until then, episodes are written from a template (still a story, just plainer).' Yellow
        }
        2 {
            if ($line -match 'provider=ollama' -and $line -match 'model=(\S+)') {
                Say "  The model is not downloaded yet. Run this once in PowerShell:   ollama pull $($Matches[1])" Yellow
            } else {
                Say '  The service runs but does not know that model name. Copy the exact model id from its dashboard into [llm] model.' Yellow
            }
            Say '  Until then, episodes are written from a template.' Yellow
        }
        3 {
            if ($line -match 'provider=') { Say "  Cloud LLM configured but not allowed. Set allow_cloud = true in $toml if you want to use it." Yellow }
            else { Show-Problem $res 'Reading pipestory.toml' }
        }
    }
    return $code
}

# --------------------------------------------------------------- collector --

function Invoke-Collector([string]$arguments) {
    $p = Start-Process -FilePath $collector -ArgumentList $arguments -Wait -PassThru -WindowStyle Hidden
    return $p.ExitCode
}
function Test-CollectorRunning { return ((Invoke-Collector 'status') -eq 0) }
function Start-Collector {
    if (Test-CollectorRunning) { Say 'The collector is already running. Good, keeping it.' Green; return }
    Start-Process -FilePath $collector | Out-Null
    Start-Sleep -Seconds 3
    if (-not (Test-CollectorRunning)) {
        Say 'The collector did not start. See the log for the reason:' Red
        Say "  $dataDir\logs\collector.log"
        Say 'If Windows showed "Windows protected your PC", click "More info" then "Run anyway" and run this script again.'
        exit 1
    }
    Say 'Collector started. It runs in the background with no window.' Green
}
function Stop-Collector {
    if (-not (Test-CollectorRunning)) { Say 'The collector is not running.' Yellow; return }
    $code = Invoke-Collector 'stop'
    if ($code -eq 0) { Say 'Collector stopped cleanly.' Green } else { Say "Stopping the collector returned code $code." Yellow }
}

# --------------------------------------------------------------------- app --

function Test-AppInstalled {
    return (Test-Path 'HKCU:\Software\Classes\pipestory') -or (Test-Path 'Registry::HKEY_CLASSES_ROOT\pipestory')
}
function Install-App {
    if ($Unattended -or (Test-AppInstalled)) { return }
    if (-not (Test-Path $installer)) { Say 'The app installer is missing; episodes will open as Markdown instead.' Yellow; return }
    Say ''
    $a = Read-Host 'The PipeStory app is not installed yet. Install it now? (Y/n)'
    if ($a -match '^[nN]') { return }
    Say 'Starting the installer. If Windows asks "Do you want to allow this app...", click Yes; if SmartScreen appears, click "More info" then "Run anyway".'
    Start-Process -FilePath $installer -Wait
    if (Test-AppInstalled) { Say 'App installed.' Green } else { Say 'The app does not seem to be installed; continuing with Markdown.' Yellow }
}
function Open-Episode($doc) {
    if ($Unattended) { return }
    if (Test-AppInstalled) {
        Start-Process "pipestory://episode/$($doc.story_date)"
        Say "Opened episode $($doc.episode_no) in the PipeStory app." Green
    } else {
        Start-Process $doc.markdown_path
        Say "Opened $($doc.markdown_path)" Green
    }
}

function Get-Episode([string]$which, [string]$voice) {
    $argv = @('episode', '--date', $which, '--json', '--no-toast')
    if ($voice) { $argv += @('--voice', $voice) }
    if ($ApproveCloud) { $argv += '--approve-cloud' }
    $res = Invoke-Exe $pipeline $argv
    $res.Err -split "`r?`n" | Where-Object { $_ } | ForEach-Object { Say "  $_" DarkGray }
    if ($res.Code -ne 0) { Show-Problem $res 'Writing the episode'; return $null }
    try { return (($res.Out -join "`n") | ConvertFrom-Json) }
    catch { Say "The episode came back in an unexpected form: $($_.Exception.Message)" Red; return $null }
}

function Show-Episode($doc) {
    Say ''
    Say "Episode $($doc.episode_no) - $($doc.date_label)" Cyan
    Say "  $($doc.title)" White
    Say "  $($doc.dek)"
    Say "  voice: $($doc.voice)   narrator: $($doc.model)   validation: $($doc.validation_status)"
    if ($doc.fallback_reason) { Say "  template because: $($doc.fallback_reason)" Yellow }
    Say "  Markdown: $($doc.markdown_path)"
}

function Build-And-Open([string]$which) {
    Say ''
    Say "Building story day '$which' and writing its episode (a local LLM can take 1-3 minutes) ..." Cyan
    $runArgs = @('run', '--date', $which, '--force')
    if ($ApproveCloud) { $runArgs += '--approve-cloud' }
    if ($Unattended) { $runArgs += '--no-toast' }
    $run = Invoke-Exe $pipeline $runArgs -Live
    if ($run.Code -eq 3 -or $run.Code -eq -1) { Show-Problem $run 'Building the day'; exit 1 }
    if ($run.Code -ne 0) {
        if ($run.Err) { $run.Err -split "`r?`n" | Where-Object { $_ } | ForEach-Object { Say "  $_" Red } }
        Say 'Some pipeline steps failed (see "failed" above). Please send the text above back.' Yellow
    }
    $rep = Invoke-Exe $pipeline @('report', '--date', $which, '--no-open')
    if ($rep.Code -ne 0) { Show-Problem $rep 'Writing the report' }
    $doc = Get-Episode $which $null
    if (-not $doc) { exit 1 }
    Show-Episode $doc
    Install-App
    Open-Episode $doc
    if ($Unattended) { return }
    Say ''
    $a = Read-Host 'Regenerate this episode in the other voices too, to compare? (y/N)'
    if ($a -match '^[yY]') {
        foreach ($v in @('roast', 'coach', 'noir') | Where-Object { $_ -ne $doc.voice }) {
            Say "Writing the $v version ..." Cyan
            $d2 = Get-Episode $which $v
            if ($d2) { Show-Episode $d2 }
        }
        Say 'The app now shows the last voice; use the Roast / Coach / Noir buttons to switch (instant, they are cached).' Green
        Open-Episode $doc
    }
    Say ''
    Say "Prompt logs (what was or would be sent to the LLM): $dataDir\logs\prompts\" Gray
    Say 'Go through the checklist in TESTING-M2.md and send back what looks wrong.'
}

# -------------------------------------------------------------------- main --

if ($Stop) { Stop-Collector; exit 0 }
Initialize-Config
if ($LlmOnly) { $c = Test-Llm; exit $c }
if ($Unattended) {
    [void](Test-Llm)
    Build-And-Open $Day
    exit 0
}

if ($Start) {
    Start-Collector
    Say ''
    Say 'Leave the PC as you normally would. Tomorrow after 04:00, run:'
    Say '  powershell -ExecutionPolicy Bypass -File .\m2-check.ps1 -Day yesterday' Cyan
    exit 0
}

Say 'PipeStory M2 check' Cyan
Say "Data folder: $dataDir"
[void](Test-Llm)

if ($Day -eq 'yesterday') {
    Build-And-Open 'yesterday'
    exit 0
}

Start-Collector
Say ''
Say 'Now use the PC normally for at least 30 minutes (a full day is better). A good test day includes:' Cyan
Say '  1. Real work in an editor or Office app (open a file you did not use before, for a "breakthrough").'
Say '  2. Some browsing in Chrome, including a few sites in a row (a "rabbit hole").'
Say '  3. A break away from the PC of 15 minutes or more (the "interlude").'
Say ''
Say 'Keep this window open. Come back here when you are done.' Yellow
[void](Read-Host 'Press Enter to stop collecting and write the episode')
Stop-Collector
Build-And-Open 'today'

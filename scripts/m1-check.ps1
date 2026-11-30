<#
.SYNOPSIS
  PipeStory M1 check: collect your real screen activity, build the day, open the report.

.DESCRIPTION
  Run from the folder you unzipped (pipestory-collector.exe and pipestory.exe must sit next to this script):

    powershell -ExecutionPolicy Bypass -File .\m1-check.ps1                 # today: collect now, press Enter when done
    powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Start          # start the collector and leave it running (e.g. overnight)
    powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Day yesterday  # build + open the report for yesterday's full day
    powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Stop           # stop a collector left running
    powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Day today -Unattended   # build only, no browser, no questions (CI)

  Everything stays in %LOCALAPPDATA%\PipeStory. Nothing is sent anywhere.
#>
[CmdletBinding()]
param(
    [ValidateSet('today', 'yesterday')]
    [string]$Day = 'today',
    [switch]$Start,
    [switch]$Stop,
    [switch]$Unattended
)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$collector = Join-Path $here 'pipestory-collector.exe'
$pipeline = Join-Path $here 'pipestory.exe'
$dataDir = if ($env:PIPESTORY_HOME) { $env:PIPESTORY_HOME } else { Join-Path $env:LOCALAPPDATA 'PipeStory' }

function Say([string]$text, [string]$color = 'Gray') { Write-Host $text -ForegroundColor $color }
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
$tomlPath = Join-Path $dataDir 'pipestory.toml'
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
            Say "Next step: your settings file has a problem (see above). Open it with:  notepad `"$tomlPath`"" Yellow
            Say '  Fix the line it names, or rename the file to start again with the defaults, then run this script again.' Yellow
        }
        -1 { Say 'Next step: unzip the whole zip into one folder and run the script from there. If Windows blocked the program, see TESTING-M1.md section 2.' Yellow }
        default {
            Say "Next step: please send back this window's text and the file $dataDir\logs\pipeline.log (it holds the technical details)." Yellow
        }
    }
}

foreach ($f in @($collector, $pipeline)) {
    if (-not (Test-Path $f)) {
        Say "Missing $f. Unzip the whole pipestory-m1-windows.zip into one folder and run this script from there." Red
        exit 1
    }
}

# Files downloaded from the internet carry a 'blocked' mark that triggers SmartScreen.
# Removing it here means Windows will not ask again for these two programs.
Get-ChildItem $here -File | ForEach-Object { try { Unblock-File $_.FullName } catch { } }

function Invoke-Collector([string]$arguments) {
    $p = Start-Process -FilePath $collector -ArgumentList $arguments -Wait -PassThru -WindowStyle Hidden
    return $p.ExitCode
}

function Test-CollectorRunning { return ((Invoke-Collector 'status') -eq 0) }

function Start-Collector {
    if (Test-CollectorRunning) {
        Say 'The collector is already running. Good, keeping it.' Green
        return
    }
    Start-Process -FilePath $collector | Out-Null
    Start-Sleep -Seconds 3
    if (-not (Test-CollectorRunning)) {
        Say 'The collector did not start. See the log for the reason:' Red
        Say "  $dataDir\logs\collector.log"
        Say 'If Windows showed "Windows protected your PC", click "More info" then "Run anyway" and run this script again.'
        Say 'If "Smart App Control" blocked it, see docs: TESTING-M1.md, section "If Windows blocks the program".'
        exit 1
    }
    Say 'Collector started. It runs in the background with no window.' Green
}

function Stop-Collector {
    if (-not (Test-CollectorRunning)) {
        Say 'The collector is not running.' Yellow
        return
    }
    $code = Invoke-Collector 'stop'
    if ($code -eq 0) { Say 'Collector stopped cleanly.' Green } else { Say "Stopping the collector returned code $code." Yellow }
}

function Build-And-Open([string]$which) {
    Say ''
    Say "Building story day '$which' ..." Cyan
    $runArgs = @('run', '--date', $which, '--force')
    if ($Unattended) { $runArgs += '--no-toast' }
    $run = Invoke-Exe $pipeline $runArgs -Live
    if ($run.Code -eq 3 -or $run.Code -eq -1) { Show-Problem $run 'Building the day'; exit 1 }
    $runCode = $run.Code
    if ($run.Err) { $run.Err -split "`r?`n" | Where-Object { $_ } | ForEach-Object { Say "  $_" Yellow } }
    Say ''
    $ops = Invoke-Exe $pipeline @('ops', '--date', $which)
    $ops.Out | ForEach-Object { Say $_ }
    $repArgs = @('report', '--date', $which)
    if ($Unattended) { $repArgs += '--no-open' }
    $rep = Invoke-Exe $pipeline $repArgs
    $rep.Out | ForEach-Object { Say $_ }
    if ($rep.Code -ne 0) {
        Show-Problem $rep 'Writing the report'
        exit 1
    }
    Say ''
    if ($runCode -ne 0) {
        Say 'Some pipeline steps failed (see "failed" above). The report shows what was built.' Yellow
    }
    Say "The report opened in your browser. It is saved in $dataDir\reports\." Green
    Say 'Go through the checklist in TESTING-M1.md and send back what looks wrong.'
}

if ($Stop) { Stop-Collector; exit 0 }

if ($Start) {
    Start-Collector
    Say ''
    Say 'Leave the PC as you normally would (sleep, lock, shut the lid - all fine).'
    Say 'Tomorrow after 04:00, run:'
    Say '  powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Day yesterday' Cyan
    exit 0
}

if ($Unattended) {
    Build-And-Open $Day
    exit 0
}

if ($Day -eq 'yesterday') {
    if (Test-CollectorRunning) { Say 'The collector keeps running in the background; that is fine.' }
    Build-And-Open 'yesterday'
    Say ''
    Say 'To stop the collector:  powershell -ExecutionPolicy Bypass -File .\m1-check.ps1 -Stop'
    exit 0
}

Say 'PipeStory M1 check' Cyan
Say "Data folder: $dataDir"
Start-Collector
Say ''
Say 'Now use the PC normally, for at least 30 minutes (a full day is even better). Please include:' Cyan
Say '  1. Several apps: browser (Chrome), editor, terminal, a Store app such as Calculator or Photos.'
Say '  2. Some Chrome browsing, ideally in two Chrome profiles.'
Say '  3. A lock and unlock:  Windows key + L, wait a minute, sign back in.'
Say '  4. A sleep and wake:   Start > Power > Sleep, wait at least 2 minutes, wake it up.'
Say '  5. Walk away for more than 5 minutes once (idle time).'
Say '  6. Optional: a terminal opened with "Run as administrator", a YouTube video, a Teams or Zoom call.'
Say ''
Say 'Keep this window open. Come back here when you are done.' Yellow
[void](Read-Host 'Press Enter to stop collecting and build the report')
Stop-Collector
Build-And-Open 'today'

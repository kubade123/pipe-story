# Stage the app's sidecars for `tauri build`: pipestory.exe + its `pipeline` folder
# (bundle.resources in tauri.conf.json) and the collector.
#   pwsh tools/ci/stage_sidecars.ps1 -Pipeline dist\pipestory -Collector collector\target\release\pipestory-collector.exe
param([Parameter(Mandatory)][string]$Pipeline, [Parameter(Mandatory)][string]$Collector)
$ErrorActionPreference = 'Stop'
$bin = Join-Path $PSScriptRoot '..\..\app\src-tauri\binaries'
New-Item -ItemType Directory -Force $bin | Out-Null
Remove-Item -Recurse -Force (Join-Path $bin 'pipeline') -ErrorAction SilentlyContinue
Copy-Item (Join-Path $Pipeline 'pipestory.exe') (Join-Path $bin 'pipestory-x86_64-pc-windows-msvc.exe') -Force
Copy-Item (Join-Path $Pipeline 'pipeline') (Join-Path $bin 'pipeline') -Recurse -Force
Copy-Item $Collector (Join-Path $bin 'pipestory-collector-x86_64-pc-windows-msvc.exe') -Force
Write-Host "sidecars staged in $((Resolve-Path $bin).Path): $((Get-ChildItem (Join-Path $bin 'pipeline') -Recurse -File).Count) files in pipeline\"

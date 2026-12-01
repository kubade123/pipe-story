# Build the pipeline CLI with PyInstaller (CI and release use this one script).
#
# --onedir, not --onefile: a one-file exe unpacks ~45 MB into %TEMP% on EVERY start, so
# each Stats answer cost ~2 s on Windows; the one-folder build starts in ~0.16 s
# (tools/ci/spawn_bench.py, PR "Stats: spawn the pipeline without unpacking it").
# The supporting files go in a folder named `pipeline` next to pipestory.exe: the app
# bundles it as a resource, so the installed layout is
#   C:\Program Files\PipeStory\pipestory.exe        (the sidecar, same path as before)
#   C:\Program Files\PipeStory\pipeline\...          (Python, DuckDB, the pipeline)
#
#   pwsh tools/ci/pyinstaller.ps1            # -> dist\pipestory\pipestory.exe + dist\pipestory\pipeline\
param([string]$Dist = 'dist', [string]$Work = 'build/pyi')
$ErrorActionPreference = 'Stop'
pyinstaller --noconfirm --onedir --contents-directory pipeline --name pipestory `
  --collect-all duckdb --collect-data pipestory --collect-all jsonschema --collect-all jsonschema_specifications `
  --hidden-import anthropic --collect-submodules anthropic --collect-all fpdf `
  --distpath $Dist --workpath $Work --specpath $Work pipeline/pyinstaller_entry.py
if ($LASTEXITCODE -ne 0) { throw 'pyinstaller failed' }
$exe = Join-Path $Dist 'pipestory\pipestory.exe'
if (-not (Test-Path $exe) -or -not (Test-Path (Join-Path $Dist 'pipestory\pipeline'))) { throw "unexpected PyInstaller layout under $Dist\pipestory" }
"{0}: {1:N1} MB in {2} files" -f (Join-Path $Dist 'pipestory'), ((Get-ChildItem (Join-Path $Dist 'pipestory') -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), (Get-ChildItem (Join-Path $Dist 'pipestory') -Recurse -File).Count

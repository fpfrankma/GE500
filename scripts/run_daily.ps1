# Invoked by the "GE500 Daily Publish" scheduled task.
# Derives the analytics layer from freshly collected observations, then rebuilds
# every read model the website serves and regenerates the market report.
# Safe to re-run: both steps fully replace their outputs.
$ErrorActionPreference = "Continue"
$project = Split-Path -Parent $PSScriptRoot
$py = "$project\.venv\Scripts\python.exe"

& $py -m ge500 analytics derive
if ($LASTEXITCODE -ne 0) { Write-Error "derive failed"; exit 1 }

& $py -m ge500 publish run
exit $LASTEXITCODE

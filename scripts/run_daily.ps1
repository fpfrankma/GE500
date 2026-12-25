# Invoked by the "GE500 Daily Publish" scheduled task.
# Collects what is still missing, derives the analytics layer from freshly collected observations, then rebuilds
# every read model the website serves and regenerates the market report.
# Safe to re-run: derive and publish fully replace their outputs. Exits 1 when
# yesterday is still not in the published index.
$ErrorActionPreference = "Continue"
$project = Split-Path -Parent $PSScriptRoot
$py = "$project\.venv\Scripts\python.exe"

# Yesterday first. Usually the hourly run has it already and this takes seconds, but after a night asleep both
# tasks start together, and publishing before the data is in would show the old day until tomorrow.
& $py -m ge500 run collect --wait 1800
if ($LASTEXITCODE -ne 0) { Write-Warning "collect had failures; publishing what is there" }

& $py -m ge500 analytics derive
if ($LASTEXITCODE -ne 0) { Write-Error "derive failed"; exit 1 }

& $py -m ge500 publish run
exit $LASTEXITCODE

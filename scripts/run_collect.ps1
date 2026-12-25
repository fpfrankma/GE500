# Invoked by the "GE500 Collector" scheduled task every hour (and at logon).
# collect is fully idempotent and self-healing: it starts PostgreSQL if needed,
# ingests the newest completed hour, heals gaps in the trailing 72h, snapshots
# /latest, and fills any missing daily windows. Safe to run manually anytime.
$ErrorActionPreference = "Continue"
$project = Split-Path -Parent $PSScriptRoot
$py = "$project\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Error "no Python environment at $py"; exit 1 }
& $py -m ge500 run collect
exit $LASTEXITCODE

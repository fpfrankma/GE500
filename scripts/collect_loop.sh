#!/bin/sh
# Hourly collector for hosts without cron or Task Scheduler (a container, a
# tmux pane): runs `run collect` now, then at 7 minutes past every UTC hour.
#
#   PYTHON=.venv/bin/python scripts/collect_loop.sh
#
# Collection is idempotent and heals gaps, so a restart loses nothing that is
# still inside the 72-hour (hourly) and 7-day (daily) heal windows.
set -u
PYTHON="${PYTHON:-python}"
cd "$(dirname "$0")/.." || exit 1
while :; do
    "$PYTHON" -m ge500 run collect || echo "collect exited with status $?" >&2
    now=$(date -u +%s)
    next=$(( now / 3600 * 3600 + 420 ))         # hh:07 UTC this hour...
    [ "$next" -le "$now" ] && next=$(( next + 3600 ))   # ...or the next one
    sleep $(( next - now ))
done

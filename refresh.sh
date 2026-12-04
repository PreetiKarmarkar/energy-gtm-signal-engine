#!/usr/bin/env bash
# Pull the latest ERCOT GIS Report and rebuild the dataset and the app.
#
#   ./refresh.sh              live pull, refreeze the bundled samples, rebuild app
#   ./refresh.sh --offline    rebuild from the bundled samples only (no network)
#
# On a successful live pull this also overwrites data/sample/*.csv so the offline copy
# is always the last good report.
set -euo pipefail

cd "$(dirname "$0")"
PY=python3
VENV=.venv

# openpyxl is the only third-party dependency, and only the .xlsx parsers need it.
# Create a local virtualenv on first run so this script works from a clean checkout.
if [ ! -x "$VENV/bin/python" ]; then
  echo "==> creating $VENV"
  "$PY" -m venv "$VENV"
  "$VENV/bin/pip" install --quiet --upgrade pip
  "$VENV/bin/pip" install --quiet -r requirements.txt
fi

if [ "${1:-}" = "--offline" ]; then
  echo "==> rebuilding from bundled sample data"
  "$VENV/bin/python" -m pipeline.build --offline
else
  echo "==> pulling the latest ERCOT GIS Report and EIA-860M fleet"
  "$VENV/bin/python" -m pipeline.build --freeze
fi

echo
echo "==> done"
echo "    dataset: data/dataset.json"
echo "    app:     app/index.html   (open it directly in a browser; no server needed)"

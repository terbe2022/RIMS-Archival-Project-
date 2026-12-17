#!/usr/bin/env bash
# Archives Accession Workbench, desktop version (macOS / Linux).
# First run creates a private Python environment in this folder; later runs start in seconds.
set -e
cd "$(dirname "$0")/.."
if [ ! -x .venv-desktop/bin/python ]; then
  echo "Setting up for the first time. This takes a few minutes..."
  python3 -m venv .venv-desktop
  .venv-desktop/bin/python -m pip install --quiet --upgrade pip
  .venv-desktop/bin/python -m pip install --quiet -r desktop/requirements-desktop.txt
fi
if [ -f desktop/lumen.key ]; then export LUMEN_API_KEY="$(head -n1 desktop/lumen.key | tr -d '\r\n')"; fi
[ -n "${LUMEN_API_KEY:-}" ] || echo "No Lumen key found in desktop/lumen.key. The \"offline\" setting still works."
RUNS="$HOME/ArchivesWorkbench/runs"; mkdir -p "$RUNS"
( sleep 2; (command -v open >/dev/null && open http://127.0.0.1:8911/app/) || xdg-open http://127.0.0.1:8911/app/ >/dev/null 2>&1 || true ) &
echo "The app is at http://127.0.0.1:8911/app/  (Ctrl+C to stop it)"
exec .venv-desktop/bin/python scripts/review_server.py --runs "$RUNS" --live --local-folders --allow-remote --port 8911

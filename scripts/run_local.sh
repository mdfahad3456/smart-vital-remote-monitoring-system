#!/usr/bin/env bash
# Run Smart Vitals without Docker (PostgreSQL must already be running; see README).
#   bash scripts/run_local.sh [scenario]      scenario: normal | demo | stress (default demo)
set -euo pipefail
cd "$(dirname "$0")/.."
export DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://smartvitals:smartvitals@localhost:5432/smartvitals}"
SCENARIO="${1:-demo}"
mkdir -p .run
echo "Starting API on :8000 ..."
(cd backend && uvicorn app.main:app --host 0.0.0.0 --port 8000 > ../.run/api.log 2>&1) &
sleep 6
echo "Starting simulator (scenario=$SCENARIO, control API :8100) ..."
python simulator/run_simulator.py --api-url http://localhost:8000 --scenario "$SCENARIO" --buffer .run/simulator_buffer.sqlite3 > .run/simulator.log 2>&1 &
echo "Starting dashboard on :8501 ..."
API_URL=http://localhost:8000 SIMULATOR_CONTROL_URL=http://localhost:8100 \
  (cd dashboard && streamlit run app.py --server.port 8501 --server.headless true --browser.gatherUsageStats false > ../.run/dashboard.log 2>&1) &
echo "Open http://localhost:8501   (API docs: http://localhost:8000/docs). Logs in .run/. Ctrl+C stops everything."
trap 'kill $(jobs -p) 2>/dev/null' EXIT
wait

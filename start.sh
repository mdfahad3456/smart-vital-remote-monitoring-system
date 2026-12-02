#!/usr/bin/env bash
# =============================================================================
#  Smart Vitals — ONE command to install, set up and start everything.
#
#    ./start.sh             install everything and start the whole system
#    ./start.sh stop        stop everything this script started
#    ./start.sh status      show what is running
#    ./start.sh logs        follow the logs
#
#  Options for ./start.sh
#    --native         skip Docker; run in a local Python virtual environment
#    --docker         Docker only (no native fallback)
#    --sqlite         native mode with a SQLite file instead of PostgreSQL
#    --scenario NAME  simulator scenario: demo (default) | normal | stress
#    --reset          wipe the database and re-seed the synthetic demo data
#    --no-backfill    skip the 3 hours of synthetic history created on first run
#    --retrain        retrain the ML model before starting (10-20 min)
#    --no-browser     do not open the dashboard in a browser
#
#  What it does, with automatic fallbacks at every step
#    1. Docker Compose (db + api + simulator + dashboard)
#         Docker missing / not running / build fails  ->  native mode
#    2. Native mode
#         Python >= 3.11 on PATH  ->  Python installed with uv  ->  Homebrew Python
#         pinned package versions ->  latest compatible versions
#         PostgreSQL with .env credentials -> start PostgreSQL / create user+db
#           -> install PostgreSQL (Homebrew)  ->  SQLite file (.run/smartvitals.sqlite3)
#         saved ML model -> retrain it -> rule-based fallback mode (built into the API)
#         default ports 8000/8501/8100 -> next free ports
#
#  macOS and Linux (Windows: run it inside WSL). All data is SYNTHETIC.
#  Logs are written to .run/*.log
# =============================================================================
set -o pipefail
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"
RUN="$ROOT/.run"
mkdir -p "$RUN"
VENV="$ROOT/.venv"
VPY="$VENV/bin/python"
SETUP_LOG="$RUN/setup.log"
OS="$(uname -s)"

# ----------------------------------------------------------------------------- output helpers
if [ -t 1 ]; then B=$'\033[1m'; G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; C=$'\033[36m'; N=$'\033[0m'; else B=""; G=""; Y=""; R=""; C=""; N=""; fi
step() { printf '\n%s==> %s%s\n' "$B$C" "$*" "$N"; }
ok()   { printf '  %s[ok]%s %s\n' "$G" "$N" "$*"; }
warn() { printf '  %s[!]%s %s\n' "$Y" "$N" "$*"; }
info() { printf '      %s\n' "$*"; }
die()  { printf '\n%s[x] %s%s\n' "$R" "$*" "$N"; printf '    Details: %s\n' "$SETUP_LOG"; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
log()  { printf '\n[%s] %s\n' "$(date '+%H:%M:%S')" "$*" >>"$SETUP_LOG"; }
show_tail() { [ -f "$1" ] && tail -n "${2:-12}" "$1" | sed 's/^/      | /'; }

http_ok() {
  if have curl; then curl -fsS -m 4 -o /dev/null "$1" 2>/dev/null
  else python3 -c 'import sys,urllib.request; urllib.request.urlopen(sys.argv[1], timeout=4)' "$1" >/dev/null 2>&1; fi
}
wait_http() {  # url seconds
  local i=0
  while [ "$i" -lt "$2" ]; do http_ok "$1" && return 0; sleep 2; i=$((i + 2)); done
  return 1
}
port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
free_port() {
  local p=$1 n=0
  while port_busy "$p" && [ "$n" -lt 50 ]; do p=$((p + 1)); n=$((n + 1)); done
  echo "$p"
}
rand() { openssl rand -hex 24 2>/dev/null || LC_ALL=C tr -dc 'a-f0-9' </dev/urandom | head -c 48; }

# ----------------------------------------------------------------------------- arguments
CMD="start"; MODE="auto"; FORCE_SQLITE=0; SCENARIO_ARG=""; RESET=0; BACKFILL=1; RETRAIN=0; BROWSER=1
while [ $# -gt 0 ]; do
  case "$1" in
    start|stop|status|logs) CMD="$1" ;;
    --native) MODE="native" ;;
    --docker) MODE="docker" ;;
    --sqlite) MODE="native"; FORCE_SQLITE=1 ;;
    --scenario) shift; SCENARIO_ARG="$1" ;;
    --scenario=*) SCENARIO_ARG="${1#*=}" ;;
    --reset) RESET=1 ;;
    --no-backfill) BACKFILL=0 ;;
    --retrain) RETRAIN=1 ;;
    --no-browser) BROWSER=0 ;;
    -h|--help) sed -n '2,36p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1 (see ./start.sh --help)"; exit 1 ;;
  esac
  shift
done
case "$SCENARIO_ARG" in ""|demo|normal|stress) ;; *) echo "--scenario must be demo, normal or stress"; exit 1 ;; esac

# ----------------------------------------------------------------------------- .env
set_env() {  # KEY VALUE  (replace or append in .env)
  if grep -q "^$1=" .env 2>/dev/null; then
    awk -v k="$1" -v v="$2" 'index($0, k "=") == 1 { print k "=" v; next } { print }' .env >.env.tmp && mv .env.tmp .env
  else
    echo "$1=$2" >>.env
  fi
}
ensure_env() {
  if [ ! -f .env ]; then
    [ -f .env.example ] || die ".env.example is missing"
    awk -v j="$(rand)" -v d="$(rand)" -v p="$(rand | cut -c1-24)" '
      /^JWT_SECRET=/        { print "JWT_SECRET=" j; next }
      /^DEVICE_KEY_SECRET=/ { print "DEVICE_KEY_SECRET=" d; next }
      /^POSTGRES_PASSWORD=/ { print "POSTGRES_PASSWORD=" p; next }
      { print }' .env.example >.env
    ok "Created .env with freshly generated secrets"
  else
    ok "Using existing .env"
  fi
  [ -n "$SCENARIO_ARG" ] && set_env SCENARIO "$SCENARIO_ARG"
  ENV_DATABASE_URL=""
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
  ENV_DATABASE_URL="${DATABASE_URL:-}"
  SCENARIO="${SCENARIO:-demo}"
}

# ----------------------------------------------------------------------------- stop / status / logs
compose() {
  if docker compose version >/dev/null 2>&1; then docker compose "$@"
  elif have docker-compose; then docker-compose "$@"
  else return 127; fi
}
stop_native() {
  [ -f "$RUN/pids" ] || return 0
  local pid
  for pid in $(cat "$RUN/pids"); do kill "$pid" 2>/dev/null; done
  sleep 2
  for pid in $(cat "$RUN/pids"); do kill -9 "$pid" 2>/dev/null; done
  rm -f "$RUN/pids"
}
stop_all() {
  local m; m="$(cat "$RUN/mode" 2>/dev/null)"
  stop_native
  if [ "$m" = "docker" ] && have docker; then compose stop >/dev/null 2>&1; fi
  rm -f "$RUN/mode"
}
read_state() { [ -f "$RUN/state" ] && . "$RUN/state"; API_PORT="${API_PORT:-8000}"; DASH_PORT="${DASH_PORT:-8501}"; SIM_PORT="${SIM_PORT:-8100}"; }
status() {
  read_state
  local m; m="$(cat "$RUN/mode" 2>/dev/null || echo 'not started')"
  echo "Mode: $m ${DB_KIND:+(database: $DB_KIND)}"
  if http_ok "http://localhost:$API_PORT/api/v1/health"; then echo "  API         up    http://localhost:$API_PORT/docs"; else echo "  API         DOWN"; fi
  if http_ok "http://localhost:$DASH_PORT/_stcore/health"; then echo "  Dashboard   up    http://localhost:$DASH_PORT"; else echo "  Dashboard   DOWN"; fi
  if http_ok "http://localhost:$SIM_PORT/status"; then echo "  Simulator   up    http://localhost:$SIM_PORT/status"; else echo "  Simulator   DOWN"; fi
}
case "$CMD" in
  stop) stop_all; echo "Smart Vitals stopped."; exit 0 ;;
  status) status; exit 0 ;;
  logs)
    if [ "$(cat "$RUN/mode" 2>/dev/null)" = "docker" ]; then compose logs -f --tail 50
    else tail -n 30 -f "$RUN/api.log" "$RUN/simulator.log" "$RUN/dashboard.log"; fi
    exit 0 ;;
esac

# ============================================================================= DOCKER
docker_ready() {
  have docker || { warn "Docker is not installed"; return 1; }
  docker info >/dev/null 2>&1 && return 0
  if [ "$OS" = "Darwin" ] && [ -d /Applications/Docker.app ]; then
    warn "Docker Desktop is not running - starting it (up to 2 minutes)"
    open -a Docker >/dev/null 2>&1
    local i=0
    while [ "$i" -lt 60 ]; do docker info >/dev/null 2>&1 && return 0; sleep 2; i=$((i + 1)); done
  fi
  warn "Docker is installed but its engine is not running"
  return 1
}
docker_fail() {
  warn "$1"
  compose logs --tail 40 >>"$RUN/docker.log" 2>&1
  show_tail "$RUN/docker.log" 10
  compose down >>"$RUN/docker.log" 2>&1
  return 1
}
run_docker() {
  step "Starting with Docker Compose"
  docker_ready || return 1
  compose version >/dev/null 2>&1 || { warn "docker compose is not available"; return 1; }
  local p
  for p in 8000 8501 8100; do
    if port_busy "$p"; then warn "Port $p is in use (Docker needs 8000, 8501 and 8100)"; return 1; fi
  done
  : >"$RUN/docker.log"
  if [ "$RESET" = 1 ]; then
    compose down -v >>"$RUN/docker.log" 2>&1
    rm -f "$RUN/backfilled-docker"
    ok "Old Docker database removed"
  fi
  info "Building images and starting database + API (first time: 5-10 minutes)..."
  compose up --build -d db api >>"$RUN/docker.log" 2>&1 || { docker_fail "docker compose build/start failed"; return 1; }
  wait_http "http://localhost:8000/api/v1/health" 240 || { docker_fail "The API container did not become healthy"; return 1; }
  ok "Database and API containers are up"
  if [ "$BACKFILL" = 1 ] && [ ! -f "$RUN/backfilled-docker" ]; then
    info "Creating 3 hours of synthetic history for the trend charts (1-3 minutes)..."
    if compose exec -T api python /srv/scripts/backfill_history.py --hours 3 >>"$RUN/docker.log" 2>&1; then
      touch "$RUN/backfilled-docker"; ok "Synthetic history created"
    else
      warn "History backfill failed (the system still works; see .run/docker.log)"
    fi
  fi
  compose up --build -d >>"$RUN/docker.log" 2>&1 || { docker_fail "Starting the simulator/dashboard containers failed"; return 1; }
  wait_http "http://localhost:8501/_stcore/health" 180 || { docker_fail "The dashboard container did not start"; return 1; }
  API_PORT=8000; DASH_PORT=8501; SIM_PORT=8100; DB_KIND="PostgreSQL 16 (container)"
  echo docker >"$RUN/mode"
  return 0
}

# ============================================================================= NATIVE: Python
py_ok() { [ -n "$1" ] && "$1" -c 'import sys, venv; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; }
find_python() {
  local c p
  for c in python3.13 python3.12 python3.11 python3 python \
           /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.13 /usr/local/bin/python3.12 \
           /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 /Library/Frameworks/Python.framework/Versions/3.12/bin/python3; do
    p="$(command -v "$c" 2>/dev/null)" || continue
    if py_ok "$p"; then PY="$p"; return 0; fi
  done
  warn "No Python 3.11+ found - getting one with uv"
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  if ! have uv; then
    log "installing uv"
    { curl -LsSf https://astral.sh/uv/install.sh | sh; } >>"$SETUP_LOG" 2>&1 ||
      python3 -m pip install --user uv >>"$SETUP_LOG" 2>&1 ||
      { [ "$OS" = "Darwin" ] && have brew && brew install uv >>"$SETUP_LOG" 2>&1; }
  fi
  if have uv && uv python install 3.13 >>"$SETUP_LOG" 2>&1; then
    p="$(uv python find 3.13 2>/dev/null)"
    if py_ok "$p"; then PY="$p"; return 0; fi
  fi
  if [ "$OS" = "Darwin" ] && have brew; then
    warn "Trying Homebrew Python 3.13"
    if brew install python@3.13 >>"$SETUP_LOG" 2>&1; then
      p="$(brew --prefix)/bin/python3.13"
      if py_ok "$p"; then PY="$p"; return 0; fi
    fi
  fi
  return 1
}
make_venv() {
  if [ -x "$VPY" ] && py_ok "$VPY" && "$VPY" -m pip --version >/dev/null 2>&1; then
    ok "Reusing virtual environment .venv ($("$VPY" -V 2>&1))"; return 0
  fi
  [ -d "$VENV" ] && { warn "Existing .venv is unusable - recreating it"; rm -rf "$VENV"; }
  log "creating venv with $PY"
  "$PY" -m venv "$VENV" >>"$SETUP_LOG" 2>&1 ||
    { have uv && uv venv --seed --python "$PY" "$VENV" >>"$SETUP_LOG" 2>&1; } ||
    return 1
  "$VPY" -m pip --version >/dev/null 2>&1 || "$VPY" -m ensurepip --upgrade >>"$SETUP_LOG" 2>&1 || return 1
  ok "Created virtual environment .venv ($("$VPY" -V 2>&1))"
}

# ============================================================================= NATIVE: packages
REQS="backend/requirements.txt dashboard/requirements.txt simulator/requirements.txt"
imports_ok() {
  "$VPY" -c 'import fastapi, uvicorn, sqlalchemy, pydantic_settings, jwt, argon2, sklearn, joblib, scipy, pandas, numpy, streamlit, plotly, requests, smartvitals_core' >/dev/null 2>&1
}
pip_q() { "$VPY" -m pip install --disable-pip-version-check "$@" >>"$SETUP_LOG" 2>&1; }
install_packages() {
  local stamp
  stamp="$(cat $REQS shared/pyproject.toml | cksum | cut -d' ' -f1)-$("$VPY" -V 2>&1 | tr ' ' '_')"
  if [ "$(cat "$RUN/.deps-ok" 2>/dev/null)" = "$stamp" ] && imports_ok; then
    ok "Python packages already installed"; return 0
  fi
  info "Installing Python packages (first time: 2-6 minutes)..."
  log "pip install pinned"
  pip_q --upgrade pip setuptools wheel
  # shellcheck disable=SC2046
  if pip_q $(for f in $REQS; do printf -- '-r %s ' "$f"; done); then
    ok "Installed the exact package versions the project was tested with"
  else
    warn "Exact versions failed for $("$VPY" -V 2>&1) - installing the latest compatible versions"
    grep -hvE '^[[:space:]]*(#|$)' $REQS | sed -E 's/[[:space:]]*#.*$//; s/[<>=!~]=.*$//' | sort -u >"$RUN/requirements-unpinned.txt"
    log "pip install unpinned"
    pip_q -r "$RUN/requirements-unpinned.txt" || {
      # psycopg can fail to install on unusual platforms; everything else is essential
      grep -v '^psycopg' "$RUN/requirements-unpinned.txt" >"$RUN/requirements-min.txt"
      pip_q -r "$RUN/requirements-min.txt" || return 1
      warn "PostgreSQL driver could not be installed - SQLite will be used"
    }
  fi
  pip_q -e shared || pip_q ./shared || return 1
  imports_ok || return 1
  echo "$stamp" >"$RUN/.deps-ok"
  ok "All packages installed"
}

# ============================================================================= NATIVE: ML model
check_model() {
  "$VPY" - <<'PY' 2>>"$SETUP_LOG"
import sys, warnings
warnings.simplefilter("ignore")
import joblib, numpy as np, sklearn
from smartvitals_core.features import FEATURE_NAMES
b = joblib.load("ml/models/smartvitals_classifier.joblib")
assert b["feature_names"] == FEATURE_NAMES, "feature list does not match the code"
p = b["model"].predict_proba(np.zeros((1, len(FEATURE_NAMES))))
assert p.shape == (1, 3)
joblib.load("ml/models/isolation_forest.joblib")
same = b.get("sklearn_version") == sklearn.__version__
print(f'{b["version"]} | trained with scikit-learn {b.get("sklearn_version")}, installed {sklearn.__version__} | {"same" if same else "DIFFERENT"}')
PY
}
retrain_model() {
  local bk; bk="$RUN/model-backup-$(date +%Y%m%d-%H%M%S)"
  warn "Retraining the ML model (10-20 minutes). The original model and reports are backed up in ${bk#$ROOT/}"
  mkdir -p "$bk" && cp -R ml/models ml/reports "$bk"/
  pip_q matplotlib || { warn "Could not install matplotlib for training"; return 1; }
  pip_q pyarrow || true
  log "training"
  if "$VPY" ml/training/train.py >"$RUN/train.log" 2>&1 && "$VPY" ml/training/evaluate_alerting.py >>"$RUN/train.log" 2>&1; then
    ok "Model retrained (results in ml/reports; training log .run/train.log)"; return 0
  fi
  warn "Retraining failed (see .run/train.log) - restoring the original model"
  cp -R "$bk/models/." ml/models/
  cp -R "$bk/reports/." ml/reports/
  return 1
}
setup_model() {
  local out
  if [ "$RETRAIN" = 1 ]; then retrain_model; fi
  if out="$(check_model)"; then
    ok "ML model loads: ${out%% |*}"
    case "$out" in *DIFFERENT*) warn "scikit-learn version differs from training (${out#*| }); predictions should still work. Use --retrain to rebuild it." ;; esac
    return 0
  fi
  warn "The saved ML model cannot be loaded with the installed packages"
  if retrain_model && out="$(check_model)"; then ok "ML model loads: ${out%% |*}"; return 0; fi
  warn "Continuing in RULE-BASED FALLBACK mode (the API classifies with adapted NEWS2 rules)"
}

# ============================================================================= NATIVE: database
add_pg_paths() {
  local d
  for d in /opt/homebrew/opt/postgresql@17/bin /opt/homebrew/opt/postgresql@16/bin /opt/homebrew/opt/postgresql@15/bin \
           /usr/local/opt/postgresql@17/bin /usr/local/opt/postgresql@16/bin /usr/local/opt/postgresql@15/bin \
           /Applications/Postgres.app/Contents/Versions/latest/bin /usr/lib/postgresql/17/bin /usr/lib/postgresql/16/bin /usr/lib/postgresql/15/bin; do
    [ -d "$d" ] && PATH="$PATH:$d"
  done
  export PATH
}
db_connect_ok() {
  "$VPY" - "$1" >/dev/null 2>&1 <<'PY'
import sys
from sqlalchemy import create_engine, text
url = sys.argv[1]
args = {"connect_timeout": 3} if url.startswith("postgresql") else {}
with create_engine(url, connect_args=args).connect() as c:
    c.execute(text("SELECT 1"))
PY
}
start_postgres() {
  port_busy 5432 && return 0
  info "PostgreSQL is not running - trying to start it..."
  log "starting postgres"
  if [ "$OS" = "Darwin" ]; then
    if have brew; then
      local f
      f="$(brew list --formula 2>/dev/null | grep -E '^postgresql(@1[5-9])?$' | head -n 1)"
      if brew list --formula 2>/dev/null | grep -qx 'postgresql@16'; then f="postgresql@16"; fi
      if [ -z "$f" ]; then
        info "Installing PostgreSQL 16 with Homebrew (a few minutes)..."
        brew install postgresql@16 >>"$SETUP_LOG" 2>&1 && f="postgresql@16"
      fi
      [ -n "$f" ] && brew services start "$f" >>"$SETUP_LOG" 2>&1
      add_pg_paths
    elif [ -d /Applications/Postgres.app ]; then
      open -a Postgres >/dev/null 2>&1
    fi
  else
    if have pg_ctlcluster && have pg_lsclusters; then
      pg_lsclusters --no-header 2>/dev/null | while read -r v c _; do pg_ctlcluster "$v" "$c" start >>"$SETUP_LOG" 2>&1; done
    fi
    port_busy 5432 || sudo -n systemctl start postgresql >>"$SETUP_LOG" 2>&1 || sudo -n service postgresql start >>"$SETUP_LOG" 2>&1
  fi
  local i=0
  while [ "$i" -lt 30 ]; do port_busy 5432 && { sleep 2; return 0; }; sleep 1; i=$((i + 1)); done
  return 1
}
pg_admin() {  # run one SQL statement as a PostgreSQL superuser, trying the usual local set-ups
  have psql || return 1
  export PGCONNECT_TIMEOUT=3
  psql -w -h localhost -d postgres -v ON_ERROR_STOP=1 -qtAc "$1" 2>>"$SETUP_LOG" && return 0
  psql -w -d postgres -v ON_ERROR_STOP=1 -qtAc "$1" 2>>"$SETUP_LOG" && return 0
  psql -w -h localhost -U postgres -d postgres -v ON_ERROR_STOP=1 -qtAc "$1" 2>>"$SETUP_LOG" && return 0
  if [ "$(id -u)" = 0 ] && have runuser; then runuser -u postgres -- psql -d postgres -v ON_ERROR_STOP=1 -qtAc "$1" 2>>"$SETUP_LOG" && return 0; fi
  sudo -n -u postgres psql -d postgres -v ON_ERROR_STOP=1 -qtAc "$1" 2>>"$SETUP_LOG" && return 0
  return 1
}
create_pg_db() {  # user password database
  log "creating role/db $1/$3"
  pg_admin "DO \$\$BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$1') THEN CREATE ROLE \"$1\" LOGIN PASSWORD '$2'; ELSE ALTER ROLE \"$1\" WITH LOGIN PASSWORD '$2'; END IF; END\$\$;" || return 1
  if [ "$(pg_admin "SELECT 1 FROM pg_database WHERE datname = '$3'")" != "1" ]; then
    pg_admin "CREATE DATABASE \"$3\" OWNER \"$1\"" || return 1
  fi
}
choose_database() {
  local u="${POSTGRES_USER:-smartvitals}" pw="${POSTGRES_PASSWORD:-smartvitals}" d="${POSTGRES_DB:-smartvitals}" url
  SQLITE_URL="sqlite:///$RUN/smartvitals.sqlite3"
  if [ "$FORCE_SQLITE" = 1 ]; then DB_URL="$SQLITE_URL"; DB_KIND="SQLite (requested)"; return; fi
  if ! "$VPY" -c 'import psycopg' >/dev/null 2>&1; then DB_URL="$SQLITE_URL"; DB_KIND="SQLite (no PostgreSQL driver)"; return; fi
  add_pg_paths
  local cands="$ENV_DATABASE_URL postgresql+psycopg://$u:$pw@localhost:5432/$d postgresql+psycopg://smartvitals:smartvitals@localhost:5432/smartvitals"
  for url in $cands; do db_connect_ok "$url" && { DB_URL="$url"; DB_KIND="PostgreSQL"; return; }; done
  if start_postgres; then
    for url in $cands; do db_connect_ok "$url" && { DB_URL="$url"; DB_KIND="PostgreSQL"; return; }; done
    if create_pg_db "$u" "$pw" "$d"; then
      url="postgresql+psycopg://$u:$pw@localhost:5432/$d"
      db_connect_ok "$url" && { DB_URL="$url"; DB_KIND="PostgreSQL (database created)"; return; }
    fi
    warn "PostgreSQL is running but the smartvitals user/database could not be created"
  else
    warn "PostgreSQL is not available"
  fi
  DB_URL="$SQLITE_URL"; DB_KIND="SQLite (fallback)"
}
init_db() {
  if [ "$RESET" = 1 ]; then
    rm -f "$RUN"/backfilled-* "$RUN/simulator_buffer.sqlite3"
    (DATABASE_URL="$DB_URL" "$VPY" scripts/reset_db.py --yes) >>"$SETUP_LOG" 2>&1
  else
    (cd backend && DATABASE_URL="$DB_URL" "$VPY" -c 'from app.main import init_database; init_database(retries=3, delay=2)') >>"$SETUP_LOG" 2>&1
  fi
}
setup_database() {
  step "Database"
  choose_database
  if ! init_db; then
    case "$DB_URL" in
      sqlite*) die "Could not create the SQLite database" ;;
      *) warn "Creating tables in PostgreSQL failed - falling back to SQLite"
         DB_URL="sqlite:///$RUN/smartvitals.sqlite3"; DB_KIND="SQLite (fallback)"
         init_db || die "Could not create the SQLite database" ;;
    esac
  fi
  ok "$DB_KIND ready (tables created, synthetic demo data seeded)"
  local marker; marker="$RUN/backfilled-$(printf '%s' "$DB_URL" | cksum | cut -d' ' -f1)"
  if [ "$BACKFILL" = 1 ] && [ ! -f "$marker" ]; then
    info "Creating 3 hours of synthetic history for the trend charts (1-3 minutes, first run only)..."
    if (DATABASE_URL="$DB_URL" "$VPY" scripts/backfill_history.py --hours 3) >>"$SETUP_LOG" 2>&1; then
      touch "$marker"; ok "Synthetic history created"
    else
      warn "History backfill failed (the live system still works; see .run/setup.log)"
    fi
  fi
}

# ============================================================================= NATIVE: start processes
start_bg() {  # name dir command...
  local name="$1" dir="$2"; shift 2
  (cd "$dir" && exec nohup "$@" >"$RUN/$name.log" 2>&1) &
  echo $! >>"$RUN/pids"
}
start_native() {
  step "Starting the services"
  API_PORT="$(free_port 8000)"; DASH_PORT="$(free_port 8501)"; SIM_PORT="$(free_port 8100)"
  [ "$API_PORT" != 8000 ] && warn "Port 8000 busy - API uses $API_PORT"
  [ "$DASH_PORT" != 8501 ] && warn "Port 8501 busy - dashboard uses $DASH_PORT"
  [ "$SIM_PORT" != 8100 ] && warn "Port 8100 busy - simulator control uses $SIM_PORT"
  export DATABASE_URL="$DB_URL"
  : >"$RUN/pids"

  start_bg api "$ROOT/backend" "$VPY" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT"
  if ! wait_http "http://127.0.0.1:$API_PORT/api/v1/health" 120; then
    warn "The API did not start. Last lines of .run/api.log:"; show_tail "$RUN/api.log" 15
    stop_native; die "API failed to start"
  fi
  ok "API running on port $API_PORT"
  if curl -fsS -m 4 "http://127.0.0.1:$API_PORT/api/v1/health" 2>/dev/null | grep -q '"fallback_mode":true'; then
    warn "API is in rule-based FALLBACK mode (ML model not loaded)"
  fi

  start_bg simulator "$ROOT" "$VPY" simulator/run_simulator.py --api-url "http://127.0.0.1:$API_PORT" \
    --scenario "$SCENARIO" --buffer "$RUN/simulator_buffer.sqlite3" --control-port "$SIM_PORT" \
    --device-secret "${DEVICE_KEY_SECRET:-dev-only-device-secret-change-me}"
  if wait_http "http://127.0.0.1:$SIM_PORT/status" 60; then ok "Simulator running (scenario: $SCENARIO, ${SEED_PATIENTS:-12} patients)"
  else warn "Simulator did not start (dashboard still works). Last lines:"; show_tail "$RUN/simulator.log" 10; fi

  export API_URL="http://127.0.0.1:$API_PORT" SIMULATOR_CONTROL_URL="http://127.0.0.1:$SIM_PORT"
  start_bg dashboard "$ROOT/dashboard" "$VPY" -m streamlit run app.py --server.port "$DASH_PORT" \
    --server.address 127.0.0.1 --server.headless true --browser.gatherUsageStats false
  if ! wait_http "http://127.0.0.1:$DASH_PORT/_stcore/health" 90; then
    warn "The dashboard did not start. Last lines of .run/dashboard.log:"; show_tail "$RUN/dashboard.log" 15
    stop_native; die "Dashboard failed to start"
  fi
  ok "Dashboard running on port $DASH_PORT"
  echo native >"$RUN/mode"
}
run_native() {
  step "Setting up Python"
  find_python || die "Could not find or install Python 3.11+. Install Python 3.13 from https://www.python.org/downloads/ and run ./start.sh again."
  ok "Using $PY ($("$PY" -V 2>&1))"
  make_venv || die "Could not create a Python virtual environment"
  install_packages || { show_tail "$SETUP_LOG" 15; die "Installing Python packages failed"; }
  step "ML model"
  setup_model
  setup_database
  start_native
}

# ============================================================================= MAIN
printf '%sSmart Vitals - setup and start%s  (educational prototype, synthetic data only)\n' "$B" "$N"
log "===== start.sh $CMD mode=$MODE"
step "Configuration"
ensure_env
read_state
prev_mode="$(cat "$RUN/mode" 2>/dev/null)"
stop_native
if [ "$prev_mode" = "docker" ] && [ "$MODE" = "native" ]; then compose down >/dev/null 2>&1; fi
rm -f "$RUN/mode" "$RUN/state"

DB_KIND=""
started=""
if [ "$MODE" != "native" ]; then
  if run_docker; then started="docker"
  elif [ "$MODE" = "docker" ]; then die "Docker start failed (see .run/docker.log)"
  else warn "Docker route not possible - falling back to native mode (Python virtual environment)"; fi
fi
[ -z "$started" ] && { run_native; started="native"; }

printf 'API_PORT=%s\nDASH_PORT=%s\nSIM_PORT=%s\nDB_KIND="%s"\n' "$API_PORT" "$DASH_PORT" "$SIM_PORT" "$DB_KIND" >"$RUN/state"

DASH_URL="http://localhost:$DASH_PORT"
printf '\n%s%sSmart Vitals is running%s  (%s, database: %s)\n' "$B" "$G" "$N" "$started" "$DB_KIND"
echo "  Dashboard        $DASH_URL"
echo "  API docs         http://localhost:$API_PORT/docs"
echo "  Simulator status http://localhost:$SIM_PORT/status   (scenario: ${SCENARIO})"
echo ""
echo "  Sign in (synthetic demo accounts):"
echo "    admin / ${DEMO_ADMIN_PASSWORD:-Admin#2026}"
echo "    dr.patel, dr.okafor, dr.chen / ${DEMO_CLINICIAN_PASSWORD:-Clinician#2026}"
echo "    patient.sv0001 / ${DEMO_PATIENT_PASSWORD:-Patient#2026}"
echo ""
echo "  ./start.sh status   ./start.sh logs   ./start.sh stop"
[ "$SCENARIO" = "demo" ] && echo "  The scripted demo events play over the next ~4 minutes (see the Simulator control page)."
if [ "$BROWSER" = 1 ]; then
  if [ "$OS" = "Darwin" ]; then open "$DASH_URL" >/dev/null 2>&1
  elif [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && have xdg-open; then xdg-open "$DASH_URL" >/dev/null 2>&1 & fi
fi
exit 0

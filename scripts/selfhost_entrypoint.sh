#!/bin/sh
# Single-container selfhost entry: DB bootstrap + optional Dagster daemon + API/SPA.
# Daemon uses in-process code location (-m), so no separate code-server is required.
set -eu

APP_DIR="${APP_DIR:-/app}"
VENV_BIN="${VENV_BIN:-$APP_DIR/.venv/bin}"
export PATH="$VENV_BIN:$PATH"
export DEPLOY_MODE="${DEPLOY_MODE:-selfhost}"
export SCNGS_DATA_DIR="${SCNGS_DATA_DIR:-/data}"

# Prefer a path under the selfhost data volume so one bind-mount persists runs.
export DAGSTER_HOME="${DAGSTER_HOME:-$SCNGS_DATA_DIR/dagster_home}"
mkdir -p "$DAGSTER_HOME" "$SCNGS_DATA_DIR"

_ensure_dagster_yaml() {
  target="$DAGSTER_HOME/dagster.yaml"
  if [ -f "$target" ]; then
    return 0
  fi
  # Minimal instance config; paths stay inside DAGSTER_HOME for single-volume deploys.
  cat >"$target" <<EOF
storage:
  sqlite:
    base_dir: $DAGSTER_HOME/storage

local_artifact_storage:
  module: dagster.core.storage.root
  class: LocalArtifactStorage
  config:
    base_dir: $DAGSTER_HOME/artifacts

compute_logs:
  module: dagster.core.storage.local_compute_log_manager
  class: LocalComputeLogManager
  config:
    base_dir: $DAGSTER_HOME/compute_logs

scheduler:
  module: dagster.core.scheduler
  class: DagsterDaemonScheduler

run_coordinator:
  module: dagster.core.run_coordinator
  class: QueuedRunCoordinator
  config:
    max_concurrent_runs: 3

run_launcher:
  module: dagster.core.launcher
  class: DefaultRunLauncher

telemetry:
  enabled: false
EOF
}

DAEMON_PID=""
cleanup() {
  if [ -n "${DAEMON_PID}" ] && kill -0 "$DAEMON_PID" 2>/dev/null; then
    kill "$DAEMON_PID" 2>/dev/null || true
    wait "$DAEMON_PID" 2>/dev/null || true
  fi
}
trap cleanup INT TERM EXIT

cd "$APP_DIR"

echo "[entrypoint] bootstrap database"
python -m app.selfhost_db_bootstrap

enable_daemon="${NOVWR_ENABLE_DAGSTER_DAEMON:-true}"
case "$(printf '%s' "$enable_daemon" | tr '[:upper:]' '[:lower:]')" in
  0|false|no|off)
    echo "[entrypoint] Dagster daemon disabled (NOVWR_ENABLE_DAGSTER_DAEMON=$enable_daemon)"
    ;;
  *)
    _ensure_dagster_yaml
    echo "[entrypoint] starting dagster-daemon (DAGSTER_HOME=$DAGSTER_HOME, module=dagster_pipeline.definitions)"
    # -m loads definitions in-process; no code-server / workspace gRPC required.
    dagster-daemon run -m dagster_pipeline.definitions -d "$APP_DIR" &
    DAEMON_PID=$!
    ;;
esac

echo "[entrypoint] starting uvicorn :8000"
# Replace shell with API so it receives signals after trap cleanup runs on EXIT via...
# Use exec so uvicorn is PID1-ish; trap still runs on signal before exit if we don't exec.
# Prefer exec for correct signal handling of the main process; daemon is best-effort child.
trap - EXIT
if [ -n "${DAEMON_PID}" ]; then
  # Keep trap for INT/TERM to stop daemon when the container is stopped.
  trap 'cleanup; exit 0' INT TERM
  uvicorn app.main:app --host 0.0.0.0 --port 8000 &
  UV_PID=$!
  wait "$UV_PID"
  status=$?
  cleanup
  exit "$status"
else
  exec uvicorn app.main:app --host 0.0.0.0 --port 8000
fi

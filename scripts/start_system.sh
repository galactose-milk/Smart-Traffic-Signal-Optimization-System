#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════
#  Smart Traffic Signal Optimization System — Start All Modules
# ═══════════════════════════════════════════════════════════════
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$PROJECT_DIR/logs"
PID_DIR="$PROJECT_DIR/.pids"

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
CYAN='\033[0;36m'
NC='\033[0m'

mkdir -p "$LOG_DIR" "$PID_DIR"

log() { echo -e "${CYAN}[$(date '+%H:%M:%S')]${NC} $1"; }
ok()  { echo -e "${GREEN}[✓]${NC} $1"; }
err() { echo -e "${RED}[✗]${NC} $1"; }
warn(){ echo -e "${YELLOW}[!]${NC} $1"; }

banner() {
    echo -e "${CYAN}"
    echo "╔══════════════════════════════════════════════════╗"
    echo "║   🚦 Smart Traffic Signal Optimization System   ║"
    echo "║              System Startup Script               ║"
    echo "╚══════════════════════════════════════════════════╝"
    echo -e "${NC}"
}

check_redis() {
    log "Checking Redis server..."
    if command -v redis-cli &>/dev/null && redis-cli ping &>/dev/null; then
        ok "Redis is running"
        return 0
    fi
    warn "Redis not running. Attempting to start..."
    if command -v redis-server &>/dev/null; then
        redis-server --daemonize yes --loglevel warning
        sleep 1
        if redis-cli ping &>/dev/null; then
            ok "Redis started successfully"
            return 0
        fi
    fi
    err "Could not start Redis. Install with: sudo apt install redis-server"
    exit 1
}

check_camera() {
    log "Checking camera device..."
    if [ -e /dev/video0 ]; then
        ok "Camera device found (/dev/video0)"
    else
        warn "No camera at /dev/video0 — capture module may use fallback"
    fi
}

activate_venv() {
    if [ -d "$PROJECT_DIR/venv" ]; then
        source "$PROJECT_DIR/venv/bin/activate"
        ok "Virtual environment activated"
    else
        warn "No venv found. Using system Python."
    fi
}

start_module() {
    local name="$1"
    local module="$2"
    local pid_file="$PID_DIR/${name}.pid"

    if [ -f "$pid_file" ] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
        warn "$name already running (PID $(cat "$pid_file"))"
        return
    fi

    log "Starting $name..."
    cd "$PROJECT_DIR"
    python3 -m "$module" > "$LOG_DIR/${name}.log" 2>&1 &
    local pid=$!
    echo "$pid" > "$pid_file"
    sleep 1

    if kill -0 "$pid" 2>/dev/null; then
        ok "$name started (PID $pid)"
    else
        err "$name failed to start. Check $LOG_DIR/${name}.log"
    fi
}

# ─── Main ─────────────────────────────────────────────────────
banner
check_redis
check_camera
activate_venv

log "Starting modules..."
echo ""
start_module "capture"    "capture.camera"
start_module "detector"   "processing.detector"
start_module "controller" "control.signal_controller"
start_module "dashboard"  "dashboard.app"

echo ""
echo -e "${GREEN}═══════════════════════════════════════════════${NC}"
echo -e "${GREEN}  All modules started!${NC}"
echo -e "${GREEN}  Dashboard: http://localhost:5050${NC}"
echo -e "${GREEN}  Logs: $LOG_DIR/${NC}"
echo -e "${GREEN}═══════════════════════════════════════════════${NC}"
echo ""
log "Use ./scripts/stop_system.sh to stop all modules"
log "Use ./scripts/monitor.sh to check system health"

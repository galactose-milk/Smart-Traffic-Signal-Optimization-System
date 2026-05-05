#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════
#  Smart Traffic Signal Optimization System — Stop All
# ═══════════════════════════════════════════════════════════
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
PID_DIR="$PROJECT_DIR/.pids"

RED='\033[0;31m'
GREEN='\033[0;32m'
CYAN='\033[0;36m'
NC='\033[0m'

log() { echo -e "${CYAN}[$(date '+%H:%M:%S')]${NC} $1"; }
ok()  { echo -e "${GREEN}[✓]${NC} $1"; }

echo -e "${RED}"
echo "╔══════════════════════════════════════════════════╗"
echo "║   🚦 Stopping Traffic Signal System              ║"
echo "╚══════════════════════════════════════════════════╝"
echo -e "${NC}"

MODULES=("dashboard" "controller" "detector" "capture")

for mod in "${MODULES[@]}"; do
    pid_file="$PID_DIR/${mod}.pid"
    if [ -f "$pid_file" ]; then
        pid=$(cat "$pid_file")
        if kill -0 "$pid" 2>/dev/null; then
            log "Stopping $mod (PID $pid)..."
            kill -SIGTERM "$pid" 2>/dev/null || true
            sleep 1
            # Force kill if still running
            if kill -0 "$pid" 2>/dev/null; then
                kill -9 "$pid" 2>/dev/null || true
            fi
            ok "$mod stopped"
        else
            log "$mod not running"
        fi
        rm -f "$pid_file"
    else
        log "$mod — no PID file"
    fi
done

ok "All modules stopped"

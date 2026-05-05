#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════
#  Smart Traffic Signal System — Health Monitor
# ═══════════════════════════════════════════════════════════
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
PID_DIR="$PROJECT_DIR/.pids"

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

clear
echo -e "${CYAN}${BOLD}"
echo "╔══════════════════════════════════════════════════╗"
echo "║   🚦 System Health Monitor                       ║"
echo "╠══════════════════════════════════════════════════╣"
echo -e "║   $(date '+%Y-%m-%d %H:%M:%S')                         ║"
echo "╚══════════════════════════════════════════════════╝"
echo -e "${NC}"

MODULES=("capture" "detector" "controller" "dashboard")
all_ok=true

for mod in "${MODULES[@]}"; do
    pid_file="$PID_DIR/${mod}.pid"
    printf "  %-14s" "$mod"
    
    if [ -f "$pid_file" ]; then
        pid=$(cat "$pid_file")
        if kill -0 "$pid" 2>/dev/null; then
            # Get memory usage
            mem=$(ps -o rss= -p "$pid" 2>/dev/null | awk '{printf "%.1f", $1/1024}')
            cpu=$(ps -o %cpu= -p "$pid" 2>/dev/null | awk '{printf "%.1f", $1}')
            echo -e "${GREEN}● RUNNING${NC}  PID:${pid}  MEM:${mem}MB  CPU:${cpu}%"
        else
            echo -e "${RED}● DEAD${NC}  (stale PID $pid)"
            all_ok=false
        fi
    else
        echo -e "${YELLOW}● NOT STARTED${NC}"
        all_ok=false
    fi
done

echo ""

# Check Redis
printf "  %-14s" "redis"
if command -v redis-cli &>/dev/null && redis-cli ping &>/dev/null 2>&1; then
    keys=$(redis-cli dbsize 2>/dev/null | grep -oP '\d+' || echo "?")
    echo -e "${GREEN}● RUNNING${NC}  Keys: $keys"
else
    echo -e "${RED}● DOWN${NC}"
    all_ok=false
fi

# Check camera
printf "  %-14s" "camera"
if [ -e /dev/video0 ]; then
    echo -e "${GREEN}● AVAILABLE${NC}  /dev/video0"
else
    echo -e "${YELLOW}● NOT FOUND${NC}"
fi

echo ""
# Dashboard check
printf "  %-14s" "dashboard"
if curl -s -o /dev/null -w "%{http_code}" http://localhost:5050/api/health 2>/dev/null | grep -q "200"; then
    echo -e "${GREEN}● SERVING${NC}  http://localhost:5050"
else
    echo -e "${YELLOW}● NOT RESPONDING${NC}"
fi

echo ""
if $all_ok; then
    echo -e "  ${GREEN}${BOLD}System Status: ALL OK ✓${NC}"
else
    echo -e "  ${YELLOW}${BOLD}System Status: DEGRADED ⚠${NC}"
fi
echo ""

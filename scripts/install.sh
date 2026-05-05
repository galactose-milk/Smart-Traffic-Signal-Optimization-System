#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════
#  Smart Traffic Signal System — Full Installation
# ═══════════════════════════════════════════════════════════
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

GREEN='\033[0;32m'
CYAN='\033[0;36m'
NC='\033[0m'

log() { echo -e "${CYAN}[INSTALL]${NC} $1"; }
ok()  { echo -e "${GREEN}[✓]${NC} $1"; }

echo -e "${CYAN}"
echo "╔══════════════════════════════════════════════════╗"
echo "║   🚦 Traffic System — Installation               ║"
echo "╚══════════════════════════════════════════════════╝"
echo -e "${NC}"

# System deps
log "Installing system dependencies..."
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-pip python3-venv redis-server v4l-utils
ok "System dependencies installed"

# Enable Redis
log "Enabling Redis service..."
sudo systemctl enable redis-server
sudo systemctl start redis-server
ok "Redis enabled and started"

# Python venv
log "Creating Python virtual environment..."
cd "$PROJECT_DIR"
python3 -m venv venv
source venv/bin/activate
ok "Virtual environment created"

# Python deps
log "Installing Python dependencies..."
pip install --upgrade pip -q
pip install -r requirements.txt -q
ok "Python dependencies installed"

# Make scripts executable
chmod +x "$SCRIPT_DIR"/*.sh
ok "Scripts made executable"

# Create log directory
mkdir -p "$PROJECT_DIR/logs"
ok "Log directory created"

echo ""
echo -e "${GREEN}═══════════════════════════════════════════════${NC}"
echo -e "${GREEN}  Installation complete!${NC}"
echo -e "${GREEN}  Run: ./scripts/start_system.sh${NC}"
echo -e "${GREEN}═══════════════════════════════════════════════${NC}"

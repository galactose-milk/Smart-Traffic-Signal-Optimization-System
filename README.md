# 🚦 Smart Traffic Signal Optimization System

A real-time traffic control system designed for Raspberry Pi / Linux using webcam input. Dynamically adjusts signal timing based on traffic density with modular architecture and low-latency IPC.

## Architecture

```
┌──────────────┐     ┌──────────────────┐     ┌──────────────────┐
│   Capture    │────▶│   Processing     │────▶│    Control       │
│   Module     │     │   Module         │     │    Module        │
│  (webcam)    │     │ (vehicle detect) │     │ (signal timing)  │
└──────────────┘     └──────────────────┘     └──────────────────┘
       │                      │                        │
       └──────────────┬───────┴────────────────────────┘
                      ▼
              ┌───────────────┐
              │  IPC Layer    │
              │ (Redis/JSON)  │
              └───────┬───────┘
                      ▼
              ┌───────────────┐
              │  Dashboard    │
              │  (Flask Web)  │
              └───────────────┘
```

## Modules

| Module | File | Description |
|--------|------|-------------|
| Capture | `capture/camera.py` | Webcam frame acquisition, preprocessing |
| Processing | `processing/detector.py` | Vehicle detection via OpenCV background subtraction + contour analysis |
| Processing | `processing/density.py` | Traffic density estimation per lane |
| Control | `control/signal_controller.py` | Adaptive signal timing with multi-phase logic |
| Control | `control/gpio_interface.py` | GPIO interface for traffic light hardware (RPi) |
| IPC | `ipc/message_bus.py` | Redis pub/sub message bus for inter-module communication |
| Dashboard | `dashboard/app.py` | Flask web dashboard for real-time monitoring |
| Scripts | `scripts/` | Bash automation scripts |

## Setup

### Prerequisites
```bash
# System dependencies
sudo apt-get update
sudo apt-get install -y python3 python3-pip python3-venv redis-server v4l-utils

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt
```

### Quick Start
```bash
# Start all services
./scripts/start_system.sh

# Or run individual modules
python3 -m capture.camera
python3 -m processing.detector
python3 -m control.signal_controller
python3 -m dashboard.app
```

### Access Dashboard
Open `http://localhost:5050` in your browser.

## Configuration

Edit `config/settings.json` to customize:
- Camera resolution and FPS
- Detection sensitivity thresholds
- Signal timing parameters
- Lane definitions and phases

## Hardware (Raspberry Pi)

Connect traffic light LEDs to GPIO pins as defined in `config/settings.json`:
- **North**: Red=GPIO17, Yellow=GPIO27, Green=GPIO22
- **South**: Red=GPIO5, Yellow=GPIO6, Green=GPIO13
- **East**: Red=GPIO19, Yellow=GPIO26, Green=GPIO16
- **West**: Red=GPIO20, Yellow=GPIO21, Green=GPIO12

## License

MIT License

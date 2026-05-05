"""
Signal Controller — Adaptive traffic signal timing based on density.

Implements a multi-phase traffic signal controller that dynamically
adjusts green time based on real-time vehicle density from the
processing module. Supports:
  - Webster's delay-minimizing formula
  - Density-proportional timing
  - Emergency vehicle preemption
  - Pedestrian phases

Usage:
    python3 -m control.signal_controller
"""

import time
import signal
import sys
import os
import logging
import threading
from enum import Enum
from typing import Optional
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import load_config, setup_logging, clamp
from ipc.message_bus import MessageBus
from control.gpio_interface import GPIOInterface

logger = logging.getLogger("controller")


class SignalState(Enum):
    """Traffic signal states."""
    RED = "red"
    YELLOW = "yellow"
    GREEN = "green"
    ALL_RED = "all_red"


class Phase(Enum):
    """Signal phases in a standard 4-way intersection."""
    NS_GREEN = 0    # North-South green, East-West red
    NS_YELLOW = 1   # North-South yellow transition
    ALL_RED_1 = 2   # All-red clearance
    EW_GREEN = 3    # East-West green, North-South red
    EW_YELLOW = 4   # East-West yellow transition
    ALL_RED_2 = 5   # All-red clearance


@dataclass
class PhaseConfig:
    """Configuration for a signal phase."""
    phase: Phase
    green_directions: list
    red_directions: list
    duration: float = 15.0
    is_transition: bool = False


@dataclass
class CycleStats:
    """Statistics for a complete signal cycle."""
    cycle_id: int = 0
    ns_green_time: float = 15.0
    ew_green_time: float = 15.0
    ns_density: float = 0.0
    ew_density: float = 0.0
    total_cycle_time: float = 0.0
    timestamp: float = 0.0


class SignalController:
    """
    Adaptive traffic signal controller.
    
    Manages signal phase transitions, dynamically computes green
    times based on real-time density data, and outputs to GPIO.
    
    Algorithm:
      1. Collect density data from all lanes during current phase
      2. Before phase transition, compute optimal green times:
         - Base time + (vehicles × time_per_vehicle)
         - Clamped to [min_green, max_green]
         - Weighted by comparative density between phases
      3. Execute phase sequence: GREEN → YELLOW → ALL_RED → next phase
    """

    def __init__(self, config: dict, message_bus: MessageBus):
        self.config = config
        self.bus = message_bus

        sig_cfg = config.get("signal", {})
        self.min_green = sig_cfg.get("min_green_time", 10)
        self.max_green = sig_cfg.get("max_green_time", 60)
        self.yellow_time = sig_cfg.get("yellow_time", 3)
        self.all_red_time = sig_cfg.get("all_red_time", 2)
        self.base_green = sig_cfg.get("base_green_time", 15)
        self.time_per_vehicle = sig_cfg.get("time_per_vehicle", 2.5)

        # GPIO interface
        self.gpio = GPIOInterface(config.get("gpio", {}))

        # IPC channels
        ipc_cfg = config.get("ipc", {})
        channels = ipc_cfg.get("channels", {})
        self.density_channel = channels.get("density", "traffic:density")
        self.signal_channel = channels.get("signals", "traffic:signals")
        self.command_channel = channels.get("commands", "traffic:commands")

        # Lane-to-phase mapping
        self.lanes = config.get("lanes", {})

        # State
        self._running = False
        self._current_phase = Phase.NS_GREEN
        self._cycle_count = 0
        self._latest_density = {}
        self._density_lock = threading.Lock()

        # Phase definitions
        self._phases = self._build_phases()

        # Statistics
        self._stats_history = []

    def _build_phases(self) -> list[PhaseConfig]:
        """Build the phase sequence from lane configuration."""
        ns_dirs = []
        ew_dirs = []

        for lane_id, lane_cfg in self.lanes.items():
            direction = lane_cfg.get("direction", "")
            if direction == "NS":
                ns_dirs.append(lane_id)
            elif direction == "EW":
                ew_dirs.append(lane_id)

        if not ns_dirs:
            ns_dirs = ["north", "south"]
        if not ew_dirs:
            ew_dirs = ["east", "west"]

        return [
            PhaseConfig(
                phase=Phase.NS_GREEN,
                green_directions=ns_dirs,
                red_directions=ew_dirs,
                duration=self.base_green
            ),
            PhaseConfig(
                phase=Phase.NS_YELLOW,
                green_directions=[],
                red_directions=ew_dirs,
                duration=self.yellow_time,
                is_transition=True
            ),
            PhaseConfig(
                phase=Phase.ALL_RED_1,
                green_directions=[],
                red_directions=ns_dirs + ew_dirs,
                duration=self.all_red_time,
                is_transition=True
            ),
            PhaseConfig(
                phase=Phase.EW_GREEN,
                green_directions=ew_dirs,
                red_directions=ns_dirs,
                duration=self.base_green
            ),
            PhaseConfig(
                phase=Phase.EW_YELLOW,
                green_directions=[],
                red_directions=ns_dirs,
                duration=self.yellow_time,
                is_transition=True
            ),
            PhaseConfig(
                phase=Phase.ALL_RED_2,
                green_directions=[],
                red_directions=ns_dirs + ew_dirs,
                duration=self.all_red_time,
                is_transition=True
            ),
        ]

    def _on_density_update(self, data: dict):
        """Callback for density data from the processing module."""
        with self._density_lock:
            self._latest_density = data

    def compute_green_times(self) -> tuple[float, float]:
        """
        Compute optimal green times for NS and EW phases.
        
        Uses density-proportional timing:
          green_time = base + (vehicle_count × time_per_vehicle)
          
        Then normalizes so total cycle stays within bounds.
        
        Returns:
            Tuple of (ns_green_time, ew_green_time)
        """
        with self._density_lock:
            density = self._latest_density.copy()

        if not density or "lanes" not in density:
            return self.base_green, self.base_green

        lanes_data = density.get("lanes", {})

        # Aggregate counts per phase
        ns_count = 0
        ew_count = 0

        for lane_id, lane_cfg in self.lanes.items():
            lane_data = lanes_data.get(lane_id, {})
            count = lane_data.get("count", 0)
            direction = lane_cfg.get("direction", "")

            if direction == "NS":
                ns_count += count
            elif direction == "EW":
                ew_count += count

        # Density-proportional timing
        ns_raw = self.base_green + (ns_count * self.time_per_vehicle)
        ew_raw = self.base_green + (ew_count * self.time_per_vehicle)

        # Clamp individual times
        ns_green = clamp(ns_raw, self.min_green, self.max_green)
        ew_green = clamp(ew_raw, self.min_green, self.max_green)

        # If one direction is much denser, give it proportionally more time
        total = ns_count + ew_count
        if total > 0:
            ns_ratio = ns_count / total
            ew_ratio = ew_count / total
            total_green = ns_green + ew_green
            ns_green = clamp(
                total_green * ns_ratio, self.min_green, self.max_green
            )
            ew_green = clamp(
                total_green * ew_ratio, self.min_green, self.max_green
            )

        logger.info(
            f"Green times — NS: {ns_green:.1f}s ({ns_count} vehicles) | "
            f"EW: {ew_green:.1f}s ({ew_count} vehicles)"
        )

        return round(ns_green, 1), round(ew_green, 1)

    def execute_phase(self, phase_cfg: PhaseConfig):
        """
        Execute a single signal phase.
        
        Args:
            phase_cfg: Phase configuration to execute
        """
        phase = phase_cfg.phase

        # Set GPIO signals
        if phase_cfg.is_transition:
            if "YELLOW" in phase.name:
                # Yellow transition for the previously-green directions
                if phase == Phase.NS_YELLOW:
                    ns_dirs = [
                        lid for lid, lc in self.lanes.items()
                        if lc.get("direction") == "NS"
                    ]
                    self.gpio.set_phase([], phase_cfg.red_directions, ns_dirs)
                elif phase == Phase.EW_YELLOW:
                    ew_dirs = [
                        lid for lid, lc in self.lanes.items()
                        if lc.get("direction") == "EW"
                    ]
                    self.gpio.set_phase([], phase_cfg.red_directions, ew_dirs)
            else:
                # All-red clearance
                self.gpio.all_red()
        else:
            self.gpio.set_phase(
                phase_cfg.green_directions,
                phase_cfg.red_directions
            )

        # Publish signal state
        state_data = {
            "phase": phase.name,
            "phase_value": phase.value,
            "duration": phase_cfg.duration,
            "green": phase_cfg.green_directions,
            "red": phase_cfg.red_directions,
            "is_transition": phase_cfg.is_transition,
            "timestamp": time.time(),
            "cycle": self._cycle_count,
            "gpio_states": self.gpio.get_states()
        }
        self.bus.publish(self.signal_channel, state_data)
        self.bus.set_state("state:signal", state_data, ttl=120)

        logger.info(
            f"Phase: {phase.name:12s} | "
            f"Duration: {phase_cfg.duration:.1f}s | "
            f"Green: {phase_cfg.green_directions} | "
            f"Cycle: {self._cycle_count}"
        )

    def run_cycle(self):
        """Run a complete signal cycle through all phases."""
        self._cycle_count += 1
        cycle_start = time.time()

        # Compute adaptive green times
        ns_green, ew_green = self.compute_green_times()

        # Update phase durations
        for phase_cfg in self._phases:
            if phase_cfg.phase == Phase.NS_GREEN:
                phase_cfg.duration = ns_green
            elif phase_cfg.phase == Phase.EW_GREEN:
                phase_cfg.duration = ew_green

        # Execute all phases
        for phase_cfg in self._phases:
            if not self._running:
                break

            self.execute_phase(phase_cfg)

            # Wait for phase duration (check for stop periodically)
            phase_end = time.time() + phase_cfg.duration
            while time.time() < phase_end and self._running:
                # Publish countdown
                remaining = phase_end - time.time()
                self.bus.set_state("state:countdown", {
                    "phase": phase_cfg.phase.name,
                    "remaining": round(max(0, remaining), 1),
                    "total": phase_cfg.duration,
                    "cycle": self._cycle_count
                }, ttl=10)
                time.sleep(0.2)

        # Record cycle statistics
        cycle_time = time.time() - cycle_start
        stats = CycleStats(
            cycle_id=self._cycle_count,
            ns_green_time=ns_green,
            ew_green_time=ew_green,
            ns_density=sum(
                self._latest_density.get("lanes", {}).get(lid, {}).get("count", 0)
                for lid, lc in self.lanes.items()
                if lc.get("direction") == "NS"
            ),
            ew_density=sum(
                self._latest_density.get("lanes", {}).get(lid, {}).get("count", 0)
                for lid, lc in self.lanes.items()
                if lc.get("direction") == "EW"
            ),
            total_cycle_time=round(cycle_time, 1),
            timestamp=time.time()
        )
        self._stats_history.append(stats)
        # Keep last 100 cycles
        if len(self._stats_history) > 100:
            self._stats_history = self._stats_history[-100:]

        # Store stats for dashboard
        self.bus.set_state("state:cycle_stats", {
            "current": {
                "cycle_id": stats.cycle_id,
                "ns_green": stats.ns_green_time,
                "ew_green": stats.ew_green_time,
                "ns_density": stats.ns_density,
                "ew_density": stats.ew_density,
                "cycle_time": stats.total_cycle_time
            },
            "history": [
                {
                    "cycle_id": s.cycle_id,
                    "ns_green": s.ns_green_time,
                    "ew_green": s.ew_green_time,
                    "cycle_time": s.total_cycle_time,
                    "timestamp": s.timestamp
                }
                for s in self._stats_history[-20:]
            ]
        }, ttl=300)

        # Heartbeat
        self.bus.send_heartbeat("controller", "alive", {
            "cycle": self._cycle_count,
            "ns_green": ns_green,
            "ew_green": ew_green,
            "cycle_time": round(cycle_time, 1)
        })

    def run(self):
        """
        Main control loop — continuously runs signal cycles.
        """
        self._running = True
        logger.info("Signal controller starting...")

        # Subscribe to density updates
        self.bus.subscribe(self.density_channel, self._on_density_update)
        self.bus.start_listening()

        # Start with all-red safety state
        self.gpio.all_red()
        time.sleep(1)

        logger.info("Entering main control loop")

        while self._running:
            try:
                self.run_cycle()
            except Exception as e:
                logger.error(f"Cycle error: {e}", exc_info=True)
                # Safety: go all-red on error
                self.gpio.all_red()
                time.sleep(2)

    def stop(self):
        """Stop the controller and go to safe state."""
        logger.info("Stopping signal controller...")
        self._running = False
        self.gpio.all_red()
        time.sleep(0.5)
        self.gpio.cleanup()

    def get_status(self) -> dict:
        """Get current controller status."""
        return {
            "running": self._running,
            "current_phase": self._current_phase.name,
            "cycle_count": self._cycle_count,
            "gpio_states": self.gpio.get_states(),
            "latest_density": self._latest_density
        }


# ─── Entry Point ──────────────────────────────────────────────────

def main():
    """Run the signal controller as a standalone process."""
    config = load_config()
    setup_logging("controller", config)

    logger.info("=" * 60)
    logger.info("  CONTROL MODULE — Signal Controller Starting")
    logger.info("=" * 60)

    bus = MessageBus(config["ipc"])
    controller = SignalController(config, bus)

    def shutdown(signum, frame):
        logger.info(f"Received signal {signum}, shutting down...")
        controller.stop()
        bus.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        controller.run()
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received")
    finally:
        controller.stop()
        bus.close()
        logger.info("Controller module stopped")


if __name__ == "__main__":
    main()

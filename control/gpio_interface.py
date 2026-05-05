"""
GPIO Interface — Raspberry Pi GPIO control for traffic light hardware.

Provides an abstraction layer over RPi.GPIO for controlling
traffic signal LEDs. Falls back to a simulation mode when
GPIO is unavailable (e.g., on a regular Linux PC).
"""

import logging
import time
from typing import Optional

logger = logging.getLogger("gpio")


class GPIOInterface:
    """
    Controls traffic light LEDs via Raspberry Pi GPIO pins.
    
    Supports:
      - Individual LED on/off control
      - Signal state management (red/yellow/green per direction)
      - Simulation mode for non-RPi environments
    """

    # Signal states
    RED = "red"
    YELLOW = "yellow"
    GREEN = "green"
    OFF = "off"

    def __init__(self, config: dict):
        """
        Initialize GPIO interface.
        
        Args:
            config: GPIO configuration from settings.json
        """
        self.config = config
        self.enabled = config.get("enabled", False)
        self.pins = config.get("pins", {})
        self._gpio = None
        self._simulated = not self.enabled
        self._current_states = {}

        # Initialize states
        for direction in self.pins:
            self._current_states[direction] = self.OFF

        if self.enabled:
            self._init_gpio()
        else:
            logger.info("GPIO disabled — running in simulation mode")

    def _init_gpio(self):
        """Initialize RPi.GPIO library."""
        try:
            import RPi.GPIO as GPIO
            self._gpio = GPIO
            self._gpio.setmode(GPIO.BCM)
            self._gpio.setwarnings(False)

            # Setup all pins as output
            for direction, pins in self.pins.items():
                for color, pin in pins.items():
                    self._gpio.setup(pin, GPIO.OUT)
                    self._gpio.output(pin, GPIO.LOW)
                    logger.debug(
                        f"GPIO pin {pin} ({direction}/{color}) initialized"
                    )

            logger.info("GPIO initialized successfully")
            self._simulated = False

        except (ImportError, RuntimeError) as e:
            logger.warning(f"GPIO init failed: {e}. Using simulation mode.")
            self._simulated = True

    def set_signal(self, direction: str, state: str):
        """
        Set a traffic signal to a specific state.
        
        Args:
            direction: Signal direction ("north", "south", "east", "west")
            state: Signal state ("red", "yellow", "green", "off")
        """
        if direction not in self.pins:
            logger.warning(f"Unknown direction: {direction}")
            return

        pins = self.pins[direction]
        self._current_states[direction] = state

        if self._simulated:
            logger.debug(f"[SIM] {direction.upper():6s} → {state.upper()}")
            return

        # Turn all lights off first
        for color, pin in pins.items():
            self._gpio.output(pin, self._gpio.LOW)

        # Turn on the requested light
        if state in pins:
            self._gpio.output(pins[state], self._gpio.HIGH)

    def set_phase(self, green_directions: list[str],
                  red_directions: list[str],
                  yellow_directions: Optional[list[str]] = None):
        """
        Set a complete signal phase.
        
        Args:
            green_directions: Directions to show green
            red_directions: Directions to show red
            yellow_directions: Directions to show yellow (optional)
        """
        for d in green_directions:
            self.set_signal(d, self.GREEN)
        for d in red_directions:
            self.set_signal(d, self.RED)
        if yellow_directions:
            for d in yellow_directions:
                self.set_signal(d, self.YELLOW)

    def all_red(self):
        """Set all signals to red (safety state)."""
        for direction in self.pins:
            self.set_signal(direction, self.RED)

    def all_off(self):
        """Turn off all signals."""
        for direction in self.pins:
            self.set_signal(direction, self.OFF)

    def flash_yellow(self, directions: Optional[list[str]] = None,
                     duration: float = 0.5, cycles: int = 3):
        """
        Flash yellow on specified directions (warning mode).
        
        Args:
            directions: List of directions to flash (None = all)
            duration: Flash interval in seconds
            cycles: Number of flash cycles
        """
        if directions is None:
            directions = list(self.pins.keys())

        for _ in range(cycles):
            for d in directions:
                self.set_signal(d, self.YELLOW)
            time.sleep(duration)
            for d in directions:
                self.set_signal(d, self.OFF)
            time.sleep(duration)

    def get_states(self) -> dict:
        """Get current signal states for all directions."""
        return dict(self._current_states)

    def cleanup(self):
        """Clean up GPIO resources."""
        self.all_off()
        if self._gpio and not self._simulated:
            self._gpio.cleanup()
            logger.info("GPIO cleaned up")

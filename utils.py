"""
Shared Utilities — Configuration loader, logging setup, and common helpers.
"""

import json
import os
import logging
import sys
from pathlib import Path
from typing import Optional


# ─── Paths ────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent
CONFIG_PATH = PROJECT_ROOT / "config" / "settings.json"
LOG_DIR = PROJECT_ROOT / "logs"


def load_config(config_path: Optional[str] = None) -> dict:
    """
    Load the system configuration from JSON file.
    
    Args:
        config_path: Override path to settings.json
        
    Returns:
        Parsed configuration dictionary
    """
    path = Path(config_path) if config_path else CONFIG_PATH
    if not path.exists():
        raise FileNotFoundError(f"Configuration file not found: {path}")

    with open(path, "r") as f:
        config = json.load(f)

    return config


def setup_logging(module_name: str, config: Optional[dict] = None,
                  console: bool = True) -> logging.Logger:
    """
    Configure structured logging for a module.
    
    Args:
        module_name: Name of the module (used as logger name)
        config: System config dict (for log_level and log_dir)
        console: Whether to also log to console
        
    Returns:
        Configured logger instance
    """
    if config is None:
        config = {}

    system_cfg = config.get("system", {})
    log_level = getattr(
        logging, system_cfg.get("log_level", "INFO").upper(), logging.INFO
    )
    log_dir = Path(system_cfg.get("log_dir", str(LOG_DIR)))

    # Ensure log directory exists
    log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(module_name)
    logger.setLevel(log_level)

    # Prevent duplicate handlers
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s │ %(name)-18s │ %(levelname)-7s │ %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # File handler — per-module log file
    log_file = log_dir / f"{module_name}.log"
    fh = logging.FileHandler(log_file, mode="a")
    fh.setLevel(log_level)
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    # Console handler
    if console:
        ch = logging.StreamHandler(sys.stdout)
        ch.setLevel(log_level)
        ch.setFormatter(formatter)
        logger.addHandler(ch)

    return logger


class PerformanceTimer:
    """Simple context manager for measuring execution time."""

    def __init__(self, name: str = "operation",
                 logger: Optional[logging.Logger] = None):
        self.name = name
        self.logger = logger
        self.elapsed = 0.0

    def __enter__(self):
        import time
        self._start = time.perf_counter()
        return self

    def __exit__(self, *args):
        import time
        self.elapsed = (time.perf_counter() - self._start) * 1000  # ms
        if self.logger:
            self.logger.debug(f"{self.name} took {self.elapsed:.1f}ms")


def clamp(value, min_val, max_val):
    """Clamp a value between min and max."""
    return max(min_val, min(max_val, value))

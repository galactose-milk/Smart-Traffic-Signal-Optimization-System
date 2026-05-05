"""
Camera Capture Module — Webcam frame acquisition and preprocessing.

Captures frames from a USB webcam (or CSI camera on RPi), applies
preprocessing, and publishes frames to the IPC message bus for
downstream processing.

Usage:
    python3 -m capture.camera
"""

import time
import signal
import sys
import os
import logging
import threading
from typing import Optional

import cv2
import numpy as np

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import load_config, setup_logging, PerformanceTimer
from ipc.message_bus import MessageBus

logger = logging.getLogger("capture")


class CameraCapture:
    """
    Manages webcam capture with configurable resolution, FPS,
    preprocessing pipeline, and IPC frame publishing.
    """

    def __init__(self, config: dict, message_bus: MessageBus):
        """
        Initialize the camera capture module.
        
        Args:
            config: Full system configuration dict
            message_bus: IPC message bus instance
        """
        self.config = config
        self.bus = message_bus

        cam_cfg = config.get("camera", {})
        self.device_id = cam_cfg.get("device_id", 0)
        self.resolution = tuple(cam_cfg.get("resolution", [640, 480]))
        self.target_fps = cam_cfg.get("fps", 30)
        self.warmup_frames = cam_cfg.get("warmup_frames", 30)
        self.buffer_size = cam_cfg.get("buffer_size", 2)

        ipc_cfg = config.get("ipc", {})
        self.frame_channel = ipc_cfg.get("channels", {}).get(
            "frames", "traffic:frames"
        )

        self._cap: Optional[cv2.VideoCapture] = None
        self._running = False
        self._frame_count = 0
        self._fps_actual = 0.0
        self._last_fps_time = time.time()
        self._fps_frame_count = 0

    def open(self) -> bool:
        """
        Open the camera device and configure capture parameters.
        
        Returns:
            True if camera opened successfully
        """
        logger.info(f"Opening camera device {self.device_id}...")

        # Try V4L2 backend first (Linux), fall back to default
        self._cap = cv2.VideoCapture(self.device_id, cv2.CAP_V4L2)
        if not self._cap.isOpened():
            logger.warning("V4L2 backend failed, trying default backend...")
            self._cap = cv2.VideoCapture(self.device_id)

        if not self._cap.isOpened():
            logger.error(f"Failed to open camera device {self.device_id}")
            return False

        # Configure camera properties
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.resolution[0])
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.resolution[1])
        self._cap.set(cv2.CAP_PROP_FPS, self.target_fps)
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, self.buffer_size)

        # Read actual values
        actual_w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        actual_fps = self._cap.get(cv2.CAP_PROP_FPS)

        logger.info(
            f"Camera opened: {actual_w}x{actual_h} @ {actual_fps:.1f}fps"
        )

        # Warmup — let auto-exposure stabilize
        logger.info(f"Warming up camera ({self.warmup_frames} frames)...")
        for i in range(self.warmup_frames):
            self._cap.read()

        logger.info("Camera warmup complete")
        return True

    def preprocess(self, frame: np.ndarray) -> np.ndarray:
        """
        Apply preprocessing to a raw camera frame.
        
        Pipeline:
          1. Resize to target resolution (if needed)
          2. Denoise with Gaussian blur
          3. Normalize brightness/contrast
        
        Args:
            frame: Raw BGR frame from camera
            
        Returns:
            Preprocessed BGR frame
        """
        # Ensure correct resolution
        h, w = frame.shape[:2]
        target_w, target_h = self.resolution
        if w != target_w or h != target_h:
            frame = cv2.resize(
                frame, (target_w, target_h),
                interpolation=cv2.INTER_LINEAR
            )

        # Light denoise
        frame = cv2.GaussianBlur(frame, (3, 3), 0)

        # Auto brightness/contrast normalization via CLAHE on L channel
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l_channel, a_channel, b_channel = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        l_channel = clahe.apply(l_channel)
        lab = cv2.merge([l_channel, a_channel, b_channel])
        frame = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

        return frame

    def _update_fps(self):
        """Track actual FPS."""
        self._fps_frame_count += 1
        now = time.time()
        elapsed = now - self._last_fps_time
        if elapsed >= 1.0:
            self._fps_actual = self._fps_frame_count / elapsed
            self._fps_frame_count = 0
            self._last_fps_time = now

    def capture_loop(self):
        """
        Main capture loop — reads frames, preprocesses, and publishes.
        
        Runs until self._running is set to False or camera fails.
        """
        if self._cap is None or not self._cap.isOpened():
            logger.error("Camera not opened. Call open() first.")
            return

        self._running = True
        frame_interval = 1.0 / self.target_fps
        logger.info(
            f"Starting capture loop at {self.target_fps}fps "
            f"(interval={frame_interval*1000:.1f}ms)"
        )

        consecutive_failures = 0
        max_failures = 10

        while self._running:
            loop_start = time.perf_counter()

            ret, frame = self._cap.read()
            if not ret or frame is None:
                consecutive_failures += 1
                logger.warning(
                    f"Frame grab failed ({consecutive_failures}/{max_failures})"
                )
                if consecutive_failures >= max_failures:
                    logger.error("Too many consecutive failures, stopping")
                    break
                time.sleep(0.1)
                continue

            consecutive_failures = 0
            self._frame_count += 1

            # Preprocess
            with PerformanceTimer("preprocess", logger):
                processed = self.preprocess(frame)

            # Publish to message bus
            metadata = {
                "frame_id": self._frame_count,
                "fps": round(self._fps_actual, 1),
                "timestamp": time.time()
            }
            self.bus.publish_frame(self.frame_channel, processed, metadata)

            # FPS tracking
            self._update_fps()

            # Heartbeat every 100 frames
            if self._frame_count % 100 == 0:
                self.bus.send_heartbeat("capture", "alive", {
                    "frames_captured": self._frame_count,
                    "fps": round(self._fps_actual, 1)
                })
                logger.info(
                    f"Frames: {self._frame_count} | "
                    f"FPS: {self._fps_actual:.1f}"
                )

            # Rate limiting
            elapsed = time.perf_counter() - loop_start
            sleep_time = frame_interval - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

    def stop(self):
        """Stop the capture loop."""
        logger.info("Stopping camera capture...")
        self._running = False

    def release(self):
        """Release camera resources."""
        self.stop()
        if self._cap and self._cap.isOpened():
            self._cap.release()
            logger.info("Camera released")

    def get_status(self) -> dict:
        """Get current capture module status."""
        return {
            "running": self._running,
            "frames_captured": self._frame_count,
            "fps_actual": round(self._fps_actual, 1),
            "fps_target": self.target_fps,
            "resolution": list(self.resolution),
            "device_id": self.device_id
        }


# ─── Entry Point ──────────────────────────────────────────────────

def main():
    """Run the camera capture module as a standalone process."""
    config = load_config()
    setup_logging("capture", config)

    logger.info("=" * 60)
    logger.info("  CAPTURE MODULE — Starting")
    logger.info("=" * 60)

    bus = MessageBus(config["ipc"])
    camera = CameraCapture(config, bus)

    # Graceful shutdown handler
    def shutdown(signum, frame):
        logger.info(f"Received signal {signum}, shutting down...")
        camera.release()
        bus.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    if not camera.open():
        logger.error("Failed to initialize camera. Exiting.")
        bus.close()
        sys.exit(1)

    try:
        camera.capture_loop()
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received")
    finally:
        camera.release()
        bus.close()
        logger.info("Capture module stopped")


if __name__ == "__main__":
    main()

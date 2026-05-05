"""
Vehicle Detector — OpenCV-based vehicle detection using background subtraction.

Uses MOG2 background subtractor with morphological operations and
contour analysis to detect and count vehicles in each lane ROI.

Usage:
    python3 -m processing.detector
"""

import time
import signal
import sys
import os
import logging
from typing import Optional
from dataclasses import dataclass, field

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import load_config, setup_logging, PerformanceTimer
from ipc.message_bus import MessageBus

logger = logging.getLogger("detector")


@dataclass
class Detection:
    """Represents a single vehicle detection."""
    x: int
    y: int
    w: int
    h: int
    area: float
    centroid: tuple
    lane: str = ""
    confidence: float = 0.0


@dataclass
class LaneAnalysis:
    """Analysis results for a single lane."""
    lane_id: str
    vehicle_count: int = 0
    total_area: float = 0.0
    occupancy_ratio: float = 0.0
    detections: list = field(default_factory=list)
    density_level: str = "low"


class VehicleDetector:
    """
    Detects vehicles in video frames using background subtraction,
    morphological filtering, and contour analysis.
    
    Pipeline:
      1. Extract lane ROIs from frame
      2. Apply background subtraction (MOG2)
      3. Morphological cleaning (open → close → dilate)
      4. Find and filter contours by area/aspect ratio
      5. Count vehicles and compute lane occupancy
    """

    def __init__(self, config: dict, message_bus: MessageBus):
        self.config = config
        self.bus = message_bus

        det_cfg = config.get("detection", {})
        self.min_contour_area = det_cfg.get("min_contour_area", 800)
        self.max_contour_area = det_cfg.get("max_contour_area", 50000)
        self.morph_kernel_size = tuple(det_cfg.get("morphology_kernel", [5, 5]))
        self.blur_size = tuple(det_cfg.get("gaussian_blur", [5, 5]))
        self.dilation_iters = det_cfg.get("dilation_iterations", 3)
        self.aspect_range = det_cfg.get("vehicle_aspect_ratio_range", [0.3, 4.0])
        self.detect_shadows = det_cfg.get("detect_shadows", True)

        # Background subtractor
        self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(
            history=det_cfg.get("history", 500),
            varThreshold=det_cfg.get("var_threshold", 50),
            detectShadows=self.detect_shadows
        )

        # Morphological kernel
        self.kernel = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, self.morph_kernel_size
        )

        # Lane definitions
        self.lanes = config.get("lanes", {})

        # IPC channels
        ipc_cfg = config.get("ipc", {})
        channels = ipc_cfg.get("channels", {})
        self.frame_channel = channels.get("frames", "traffic:frames")
        self.detection_channel = channels.get("detections", "traffic:detections")
        self.density_channel = channels.get("density", "traffic:density")

        # Density thresholds
        sig_cfg = config.get("signal", {})
        self.density_thresholds = sig_cfg.get(
            "density_thresholds",
            {"low": 3, "medium": 8, "high": 15}
        )

        self._running = False
        self._total_detections = 0
        self._process_count = 0

    def extract_roi(self, frame: np.ndarray, roi: list) -> np.ndarray:
        """
        Extract a region of interest from a frame.
        
        Args:
            frame: Full BGR frame
            roi: [x1, y1, x2, y2] coordinates
            
        Returns:
            Cropped frame region
        """
        x1, y1, x2, y2 = roi
        h, w = frame.shape[:2]
        # Clamp to frame bounds
        x1 = max(0, min(x1, w))
        y1 = max(0, min(y1, h))
        x2 = max(0, min(x2, w))
        y2 = max(0, min(y2, h))
        return frame[y1:y2, x1:x2].copy()

    def detect_vehicles(self, frame: np.ndarray) -> list[Detection]:
        """
        Detect vehicles in a single frame using background subtraction.
        
        Args:
            frame: BGR frame (full or ROI)
            
        Returns:
            List of Detection objects
        """
        # Convert to grayscale
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        
        # Apply Gaussian blur
        blurred = cv2.GaussianBlur(gray, self.blur_size, 0)

        # Background subtraction
        fg_mask = self.bg_subtractor.apply(blurred)

        # Remove shadows (shadow pixels = 127 in MOG2)
        if self.detect_shadows:
            fg_mask[fg_mask == 127] = 0

        # Threshold
        _, thresh = cv2.threshold(fg_mask, 200, 255, cv2.THRESH_BINARY)

        # Morphological operations to clean up noise
        # Opening: remove small noise
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, self.kernel)
        # Closing: fill small gaps
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, self.kernel)
        # Dilate: merge nearby detections
        thresh = cv2.dilate(thresh, self.kernel, iterations=self.dilation_iters)

        # Find contours
        contours, _ = cv2.findContours(
            thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        detections = []
        for contour in contours:
            area = cv2.contourArea(contour)

            # Filter by area
            if area < self.min_contour_area or area > self.max_contour_area:
                continue

            # Bounding rectangle
            x, y, w, h = cv2.boundingRect(contour)

            # Filter by aspect ratio
            aspect = w / h if h > 0 else 0
            if aspect < self.aspect_range[0] or aspect > self.aspect_range[1]:
                continue

            # Centroid
            M = cv2.moments(contour)
            if M["m00"] > 0:
                cx = int(M["m10"] / M["m00"])
                cy = int(M["m01"] / M["m00"])
            else:
                cx, cy = x + w // 2, y + h // 2

            # Confidence based on area fill ratio
            rect_area = w * h
            fill_ratio = area / rect_area if rect_area > 0 else 0
            confidence = min(1.0, fill_ratio * 1.5)

            detections.append(Detection(
                x=x, y=y, w=w, h=h,
                area=area,
                centroid=(cx, cy),
                confidence=round(confidence, 2)
            ))

        return detections

    def analyze_lane(self, frame: np.ndarray, lane_id: str,
                     lane_cfg: dict) -> LaneAnalysis:
        """
        Analyze a single lane for vehicle presence and density.
        
        Args:
            frame: Full BGR frame
            lane_id: Lane identifier string
            lane_cfg: Lane configuration with ROI
            
        Returns:
            LaneAnalysis result
        """
        roi = lane_cfg.get("roi", [0, 0, 640, 480])
        roi_frame = self.extract_roi(frame, roi)

        if roi_frame.size == 0:
            return LaneAnalysis(lane_id=lane_id)

        detections = self.detect_vehicles(roi_frame)

        # Tag detections with lane info
        for det in detections:
            det.lane = lane_id
            # Offset coordinates to full-frame space
            det.x += roi[0]
            det.y += roi[1]
            det.centroid = (det.centroid[0] + roi[0], det.centroid[1] + roi[1])

        # Calculate occupancy
        roi_area = (roi[2] - roi[0]) * (roi[3] - roi[1])
        total_det_area = sum(d.area for d in detections)
        occupancy = total_det_area / roi_area if roi_area > 0 else 0

        # Determine density level
        count = len(detections)
        if count >= self.density_thresholds.get("high", 15):
            density_level = "critical"
        elif count >= self.density_thresholds.get("medium", 8):
            density_level = "high"
        elif count >= self.density_thresholds.get("low", 3):
            density_level = "medium"
        else:
            density_level = "low"

        return LaneAnalysis(
            lane_id=lane_id,
            vehicle_count=count,
            total_area=round(total_det_area, 1),
            occupancy_ratio=round(occupancy, 4),
            detections=detections,
            density_level=density_level
        )

    def process_frame(self, frame: np.ndarray) -> dict:
        """
        Process a complete frame — analyze all lanes.
        
        Args:
            frame: Full BGR frame
            
        Returns:
            Dict with per-lane analysis and aggregate stats
        """
        self._process_count += 1
        results = {}
        total_vehicles = 0

        for lane_id, lane_cfg in self.lanes.items():
            analysis = self.analyze_lane(frame, lane_id, lane_cfg)
            total_vehicles += analysis.vehicle_count
            results[lane_id] = {
                "vehicle_count": analysis.vehicle_count,
                "occupancy": analysis.occupancy_ratio,
                "density_level": analysis.density_level,
                "total_area": analysis.total_area,
                "detections": [
                    {
                        "x": d.x, "y": d.y, "w": d.w, "h": d.h,
                        "area": d.area,
                        "centroid": d.centroid,
                        "confidence": d.confidence
                    }
                    for d in analysis.detections
                ]
            }

        self._total_detections += total_vehicles

        return {
            "timestamp": time.time(),
            "frame_id": self._process_count,
            "total_vehicles": total_vehicles,
            "lanes": results
        }

    def run(self):
        """
        Main processing loop — subscribes to frames and processes them.
        """
        self._running = True
        logger.info("Vehicle detector running, waiting for frames...")

        while self._running:
            try:
                # Poll for latest frame
                result = self.bus.get_latest_frame(self.frame_channel)
                if result is None:
                    time.sleep(0.05)
                    continue

                frame, frame_meta = result

                with PerformanceTimer("detection", logger):
                    analysis = self.process_frame(frame)

                # Add frame metadata
                analysis["frame_meta"] = frame_meta

                # Publish detection results
                self.bus.publish(self.detection_channel, analysis)

                # Publish density data (simplified for control module)
                density_data = {
                    "timestamp": analysis["timestamp"],
                    "total_vehicles": analysis["total_vehicles"],
                    "lanes": {
                        lid: {
                            "count": info["vehicle_count"],
                            "density": info["density_level"],
                            "occupancy": info["occupancy"]
                        }
                        for lid, info in analysis["lanes"].items()
                    }
                }
                self.bus.publish(self.density_channel, density_data)

                # Store latest state for dashboard
                self.bus.set_state("state:detection", analysis, ttl=10)
                self.bus.set_state("state:density", density_data, ttl=10)

                # Periodic heartbeat
                if self._process_count % 50 == 0:
                    self.bus.send_heartbeat("detector", "alive", {
                        "frames_processed": self._process_count,
                        "total_detections": self._total_detections
                    })
                    logger.info(
                        f"Processed: {self._process_count} frames | "
                        f"Detections: {self._total_detections}"
                    )

                # Small sleep to prevent CPU spinning
                time.sleep(0.03)

            except Exception as e:
                logger.error(f"Processing error: {e}", exc_info=True)
                time.sleep(0.1)

    def stop(self):
        """Stop the processing loop."""
        self._running = False
        logger.info("Vehicle detector stopped")


# ─── Entry Point ──────────────────────────────────────────────────

def main():
    """Run the vehicle detector as a standalone process."""
    config = load_config()
    setup_logging("detector", config)

    logger.info("=" * 60)
    logger.info("  PROCESSING MODULE — Vehicle Detector Starting")
    logger.info("=" * 60)

    bus = MessageBus(config["ipc"])
    detector = VehicleDetector(config, bus)

    def shutdown(signum, frame):
        logger.info(f"Received signal {signum}, shutting down...")
        detector.stop()
        bus.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        detector.run()
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received")
    finally:
        detector.stop()
        bus.close()
        logger.info("Detector module stopped")


if __name__ == "__main__":
    main()

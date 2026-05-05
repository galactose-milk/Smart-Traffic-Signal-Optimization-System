"""
Traffic Simulator — Generates synthetic traffic data for demo/testing.

Simulates vehicle density patterns across all lanes without requiring
a real camera. Useful for testing the controller and dashboard.

Usage:
    python3 -m simulation.simulator
"""
import time, sys, os, signal as sig, logging, math, random
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import load_config, setup_logging
from ipc.message_bus import MessageBus

logger = logging.getLogger("simulator")


class TrafficSimulator:
    """Generates realistic synthetic traffic density patterns."""

    def __init__(self, config, bus):
        self.config = config
        self.bus = bus
        self.lanes = config.get("lanes", {})
        ipc = config.get("ipc", {})
        ch = ipc.get("channels", {})
        self.density_channel = ch.get("density", "traffic:density")
        self._running = False
        self._tick = 0
        self._patterns = {
            "north": {"base": 5, "amplitude": 8, "period": 60, "phase": 0},
            "south": {"base": 4, "amplitude": 6, "period": 45, "phase": 15},
            "east":  {"base": 6, "amplitude": 10, "period": 50, "phase": 30},
            "west":  {"base": 3, "amplitude": 5, "period": 55, "phase": 45},
        }

    def _get_count(self, lane_id):
        p = self._patterns.get(lane_id, {"base": 3, "amplitude": 5, "period": 50, "phase": 0})
        count = p["base"] + p["amplitude"] * (0.5 + 0.5 * math.sin(2 * math.pi * (self._tick + p["phase"]) / p["period"]))
        return max(0, int(count + random.randint(-2, 2)))

    def _density_level(self, count):
        th = self.config.get("signal", {}).get("density_thresholds", {"low": 3, "medium": 8, "high": 15})
        if count >= th.get("high", 15): return "critical"
        if count >= th.get("medium", 8): return "high"
        if count >= th.get("low", 3): return "medium"
        return "low"

    def run(self):
        self._running = True
        logger.info("Simulator started — generating synthetic traffic data")
        while self._running:
            self._tick += 1
            lanes_data, total = {}, 0
            for lid in self.lanes:
                c = self._get_count(lid)
                total += c
                lanes_data[lid] = {"count": c, "density": self._density_level(c), "occupancy": round(min(1.0, c / 20.0), 3)}
            density = {"timestamp": time.time(), "total_vehicles": total, "lanes": lanes_data}
            self.bus.publish(self.density_channel, density)
            self.bus.set_state("state:density", density, ttl=10)
            det = {"timestamp": time.time(), "total_vehicles": total, "frame_id": self._tick,
                   "lanes": {lid: {"vehicle_count": d["count"], "density_level": d["density"],
                                   "occupancy": d["occupancy"], "total_area": d["count"] * 1200.0, "detections": []}
                             for lid, d in lanes_data.items()}}
            self.bus.set_state("state:detection", det, ttl=10)
            self.bus.send_heartbeat("capture", "alive", {"frames_captured": self._tick, "fps": 30.0, "simulated": True})
            self.bus.send_heartbeat("detector", "alive", {"frames_processed": self._tick, "total_detections": total, "simulated": True})
            if self._tick % 10 == 0:
                logger.info(f"Tick {self._tick} | Total: {total} | " + " | ".join(f"{k}:{v['count']}" for k, v in lanes_data.items()))
            time.sleep(1)

    def stop(self):
        self._running = False


def main():
    config = load_config()
    setup_logging("simulator", config)
    logger.info("=" * 60)
    logger.info("  SIMULATION — Synthetic Traffic Generator")
    logger.info("=" * 60)
    bus = MessageBus(config["ipc"])
    sim = TrafficSimulator(config, bus)
    def shutdown(signum, frame):
        sim.stop(); bus.close(); sys.exit(0)
    sig.signal(sig.SIGINT, shutdown)
    sig.signal(sig.SIGTERM, shutdown)
    try:
        sim.run()
    except KeyboardInterrupt:
        pass
    finally:
        sim.stop(); bus.close()

if __name__ == "__main__":
    main()

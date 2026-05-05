"""
IPC Message Bus — Redis-based pub/sub for inter-module communication.

Provides a unified interface for all modules to publish and subscribe
to channels. Supports JSON serialization, binary frame transfer,
and health heartbeats.
"""

import json
import time
import logging
import threading
import base64
from typing import Callable, Optional, Any

import numpy as np

logger = logging.getLogger(__name__)


class MessageBus:
    """
    Redis-backed message bus for inter-process communication.
    
    Supports:
      - JSON message publishing/subscribing
      - Binary frame data (numpy arrays encoded as base64)
      - Key-value state store with TTL
      - Health heartbeats
    """

    def __init__(self, config: dict):
        """
        Initialize the message bus.
        
        Args:
            config: IPC configuration dict from settings.json
        """
        self.config = config
        self.host = config.get("redis_host", "localhost")
        self.port = config.get("redis_port", 6379)
        self.db = config.get("redis_db", 0)
        self.channels = config.get("channels", {})
        self.frame_ttl = config.get("frame_ttl", 5)
        self.data_ttl = config.get("data_ttl", 30)

        self._redis = None
        self._pubsub = None
        self._subscribers: dict[str, list[Callable]] = {}
        self._listener_thread: Optional[threading.Thread] = None
        self._running = False

        self._connect()

    def _connect(self):
        """Establish Redis connection with retry logic."""
        import redis

        max_retries = 5
        for attempt in range(max_retries):
            try:
                self._redis = redis.Redis(
                    host=self.host,
                    port=self.port,
                    db=self.db,
                    decode_responses=False,
                    socket_timeout=5,
                    socket_connect_timeout=5,
                    retry_on_timeout=True
                )
                self._redis.ping()
                logger.info(
                    f"Connected to Redis at {self.host}:{self.port}/{self.db}"
                )
                return
            except Exception as e:
                wait = 2 ** attempt
                logger.warning(
                    f"Redis connection attempt {attempt + 1}/{max_retries} "
                    f"failed: {e}. Retrying in {wait}s..."
                )
                time.sleep(wait)

        raise ConnectionError(
            f"Failed to connect to Redis at {self.host}:{self.port} "
            f"after {max_retries} attempts"
        )

    # ─── Publishing ───────────────────────────────────────────────

    def publish(self, channel: str, data: dict):
        """
        Publish a JSON-serializable message to a channel.
        
        Args:
            channel: Redis channel name
            data: Dictionary to publish (will be JSON-encoded)
        """
        try:
            payload = json.dumps(data, default=str).encode("utf-8")
            self._redis.publish(channel, payload)
            logger.debug(f"Published to {channel}: {len(payload)} bytes")
        except Exception as e:
            logger.error(f"Publish error on {channel}: {e}")

    def publish_frame(self, channel: str, frame: np.ndarray,
                      metadata: Optional[dict] = None):
        """
        Publish a video frame as base64-encoded data.
        
        The frame is stored as a Redis key (with TTL) and a notification
        is published on the channel so subscribers can fetch it.
        
        Args:
            channel: Redis channel name
            frame: NumPy array (BGR image)
            metadata: Optional dict of frame metadata
        """
        try:
            frame_key = f"{channel}:latest"
            # Encode frame to JPEG for compact transfer
            import cv2
            _, buffer = cv2.imencode(
                ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80]
            )
            frame_b64 = base64.b64encode(buffer.tobytes()).decode("ascii")

            # Store frame data with TTL
            frame_data = {
                "frame": frame_b64,
                "timestamp": time.time(),
                "shape": list(frame.shape),
                "metadata": metadata or {}
            }
            self._redis.setex(
                frame_key,
                self.frame_ttl,
                json.dumps(frame_data)
            )
            # Notify subscribers
            self.publish(channel, {
                "type": "frame_ready",
                "key": frame_key,
                "timestamp": time.time()
            })
        except Exception as e:
            logger.error(f"Frame publish error: {e}")

    def get_latest_frame(self, channel: str) -> Optional[tuple]:
        """
        Retrieve the latest frame from a channel.
        
        Returns:
            Tuple of (frame_ndarray, metadata_dict) or None
        """
        try:
            frame_key = f"{channel}:latest"
            raw = self._redis.get(frame_key)
            if raw is None:
                return None

            data = json.loads(raw)
            frame_bytes = base64.b64decode(data["frame"])
            frame_arr = np.frombuffer(frame_bytes, dtype=np.uint8)

            import cv2
            frame = cv2.imdecode(frame_arr, cv2.IMREAD_COLOR)
            return frame, data.get("metadata", {})
        except Exception as e:
            logger.error(f"Frame retrieval error: {e}")
            return None

    # ─── State Store ──────────────────────────────────────────────

    def set_state(self, key: str, data: dict, ttl: Optional[int] = None):
        """Store state data in Redis with optional TTL."""
        try:
            payload = json.dumps(data, default=str)
            if ttl:
                self._redis.setex(key, ttl, payload)
            else:
                self._redis.set(key, payload)
        except Exception as e:
            logger.error(f"Set state error for {key}: {e}")

    def get_state(self, key: str) -> Optional[dict]:
        """Retrieve state data from Redis."""
        try:
            raw = self._redis.get(key)
            if raw is None:
                return None
            return json.loads(raw)
        except Exception as e:
            logger.error(f"Get state error for {key}: {e}")
            return None

    # ─── Subscribing ──────────────────────────────────────────────

    def subscribe(self, channel: str, callback: Callable[[dict], None]):
        """
        Subscribe to a channel with a callback function.
        
        Args:
            channel: Redis channel name
            callback: Function called with parsed JSON data on each message
        """
        if channel not in self._subscribers:
            self._subscribers[channel] = []
        self._subscribers[channel].append(callback)
        logger.info(f"Subscribed to channel: {channel}")

    def start_listening(self):
        """Start the background listener thread for subscriptions."""
        if not self._subscribers:
            logger.warning("No subscriptions registered, nothing to listen for")
            return

        self._pubsub = self._redis.pubsub()
        channels = list(self._subscribers.keys())
        self._pubsub.subscribe(*channels)
        logger.info(f"Listening on channels: {channels}")

        self._running = True
        self._listener_thread = threading.Thread(
            target=self._listen_loop,
            daemon=True,
            name="MessageBus-Listener"
        )
        self._listener_thread.start()

    def _listen_loop(self):
        """Internal message listener loop."""
        while self._running:
            try:
                message = self._pubsub.get_message(timeout=1.0)
                if message and message["type"] == "message":
                    channel = message["channel"]
                    if isinstance(channel, bytes):
                        channel = channel.decode("utf-8")

                    try:
                        data = json.loads(message["data"])
                    except (json.JSONDecodeError, TypeError):
                        data = {"raw": message["data"]}

                    callbacks = self._subscribers.get(channel, [])
                    for cb in callbacks:
                        try:
                            cb(data)
                        except Exception as e:
                            logger.error(
                                f"Callback error on {channel}: {e}"
                            )
            except Exception as e:
                if self._running:
                    logger.error(f"Listener error: {e}")
                    time.sleep(1)

    def stop_listening(self):
        """Stop the background listener thread."""
        self._running = False
        if self._pubsub:
            self._pubsub.unsubscribe()
            self._pubsub.close()
        if self._listener_thread and self._listener_thread.is_alive():
            self._listener_thread.join(timeout=5)
        logger.info("Message bus listener stopped")

    # ─── Health ───────────────────────────────────────────────────

    def send_heartbeat(self, module_name: str, status: str = "alive",
                       extra: Optional[dict] = None):
        """
        Send a health heartbeat for a module.
        
        Args:
            module_name: Name of the reporting module
            status: Health status string
            extra: Additional health data
        """
        heartbeat = {
            "module": module_name,
            "status": status,
            "timestamp": time.time(),
            "pid": __import__("os").getpid(),
            **(extra or {})
        }
        health_channel = self.channels.get("health", "traffic:health")
        self.publish(health_channel, heartbeat)
        # Also store as state for dashboard polling
        self.set_state(
            f"health:{module_name}",
            heartbeat,
            ttl=self.data_ttl
        )

    def get_module_health(self, module_name: str) -> Optional[dict]:
        """Get the latest health status for a module."""
        return self.get_state(f"health:{module_name}")

    # ─── Cleanup ──────────────────────────────────────────────────

    def close(self):
        """Shut down the message bus and clean up connections."""
        self.stop_listening()
        if self._redis:
            self._redis.close()
            logger.info("Redis connection closed")

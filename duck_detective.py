#!/usr/bin/env python3
"""PekingClaw web console & telemetry server (SO-ARM101).

Run with Python 3.10+ and open the printed URL:
    python3 duck_detective.py

Optional hardware flags:
    --port 8767                 Local HTTP port (default 8767)
    --live                      Robot integration mode for robot_bridge.py
    --arm-port /dev/tty...      Explicit SO-ARM101 serial port
    --enable-arm                Allow sending motion commands to a connected arm
    --camera-url http://...     External MJPEG camera stream URL
    --camera-index 0            Local OpenCV camera index (requires opencv-python)

Endpoints:
    GET  /                      Web interface
    GET  /state                 Full game state + hardware & kinematic telemetry
    GET  /stream.mjpg           Live POV camera MJPEG stream (503 when disconnected)
    POST /trigger               Invoke stationary -> random left/right pick sequence
    POST /event                 Legacy/robot_bridge state transition endpoint
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import random
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
HOME_FILE = BASE_DIR / "robot" / "home.json"

DEFAULT_PORT = os.environ.get("PEKINGCLAW_PORT", "/dev/tty.usbmodem5B790812561")
BAUD_RATE = 1_000_000
COUNTS_PER_DEG = 4096.0 / 360.0

DEFAULT_HOME_COUNTS = {
    1: 2042,
    2: 1329,
    3: 911,
    4: 1025,
    5: 1053,
    6: 1279,
}

JOINTS = [
    {"id": 1, "key": "shoulder_pan", "label": "Shoulder Pan", "min_deg": -90.0, "max_deg": 90.0},
    {"id": 2, "key": "shoulder_lift", "label": "Shoulder Lift", "min_deg": -45.0, "max_deg": 45.0},
    {"id": 3, "key": "elbow_flex", "label": "Elbow Flex", "min_deg": -45.0, "max_deg": 45.0},
    {"id": 4, "key": "wrist_flex", "label": "Wrist Flex", "min_deg": -45.0, "max_deg": 45.0},
    {"id": 5, "key": "wrist_roll", "label": "Wrist Roll", "min_deg": -60.0, "max_deg": 60.0},
    {"id": 6, "key": "gripper", "label": "Gripper", "min_deg": -35.0, "max_deg": 35.0},
]

TRANSITIONS = {
    ("ready", "duck_seen"): "shuffle",
    ("shuffle", "finish_shuffle"): "picking",
    ("picking", "picked"): "reveal",
    ("reveal", "reveal"): "result",
}

STAGE_META = {
    "stationary": {
        "label": "Stationary",
        "headline": "Arm parked at home pose",
        "detail": "Press Spacebar or the trigger button to begin a random left/right pick.",
    },
    "lifting": {
        "label": "Engaging",
        "headline": "Lifting from stationary pose",
        "detail": "Servos ramping to observation height.",
    },
    "scanning": {
        "label": "Scanning",
        "headline": "Sweeping left & right zones",
        "detail": "Evaluating both fist targets across POV field.",
    },
    "locking": {
        "label": "Locking",
        "headline": "Target acquired",
        "detail": "Aligning base pan axis onto selected fist.",
    },
    "picking": {
        "label": "Picking",
        "headline": "Executing pick tap",
        "detail": "Descending onto selected hand, then clearing.",
    },
    "returning": {
        "label": "Returning",
        "headline": "Retracting to home pose",
        "detail": "Returning smoothly to stationary park position.",
    },
}


class Conflict(ValueError):
    pass


def load_home_counts() -> dict[int, int]:
    if HOME_FILE.exists():
        try:
            raw = json.loads(HOME_FILE.read_text(encoding="utf-8"))
            parsed = {int(k): int(v) for k, v in raw.items()}
            if all(sid in parsed for sid in range(1, 7)):
                return parsed
        except (OSError, ValueError, TypeError):
            pass
    return dict(DEFAULT_HOME_COUNTS)


def smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 - 0.5 * math.cos(math.pi * t)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_pose(pose_a: dict[int, float], pose_b: dict[int, float], t: float) -> dict[int, float]:
    eased = smoothstep(t)
    return {sid: lerp(pose_a[sid], pose_b[sid], eased) for sid in range(1, 7)}


class HardwareLink:
    """Detects arm serial link & camera source without unexpectedly moving hardware."""

    def __init__(
        self,
        arm_port: str | None = None,
        enable_arm: bool = False,
        camera_url: str | None = None,
        camera_index: int | None = None,
    ):
        self.configured_arm_port = arm_port
        self.enable_arm = enable_arm
        self.camera_url = camera_url
        self.camera_index = camera_index

        self._lock = threading.Lock()
        self._bus = None
        self._cap = None
        self._arm_connected = False
        self._arm_port_detected: str | None = None
        self._arm_reason = "Arm controller not detected"
        self._arm_live_voltage: float | None = None
        self._arm_live_temp_c: float | None = None

        self._camera_connected = False
        self._camera_source: str | None = None
        self._camera_resolution: str | None = None
        self._camera_fps: float = 0.0
        self._camera_reason = "No POV camera connected"

        self._last_probe = 0.0
        self.probe(force=True)

    def _find_serial_port(self) -> str | None:
        candidates = []
        if self.configured_arm_port:
            candidates.append(self.configured_arm_port)
        else:
            candidates.append(DEFAULT_PORT)
            for pattern in ("/dev/tty.usbmodem*", "/dev/ttyACM*", "/dev/ttyUSB*"):
                candidates.extend(sorted(glob.glob(pattern)))
        for path in candidates:
            if path and os.path.exists(path):
                return path
        return None

    def probe(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_probe < 2.0:
            return
        self._last_probe = now

        # 1. Probe arm serial port
        port = self._find_serial_port()
        with self._lock:
            self._arm_port_detected = port
            if port is None:
                if self._bus is not None:
                    try:
                        self._bus.close()
                    except Exception:
                        pass
                    self._bus = None
                self._arm_connected = False
                self._arm_live_voltage = None
                self._arm_live_temp_c = None
                self._arm_reason = f"Port not detected ({self.configured_arm_port or DEFAULT_PORT})"
            else:
                if self.enable_arm:
                    self._ensure_bus_locked(port)
                else:
                    # Port exists on host, but active serial control requires --enable-arm
                    self._arm_connected = False
                    self._arm_reason = f"Port found ({port}) — start with --enable-arm to link"

        # 2. Probe camera source
        self._probe_camera()

    def _ensure_bus_locked(self, port: str) -> None:
        if self._bus is not None:
            self._arm_connected = True
            self._arm_reason = f"Linked on {port}"
            return
        try:
            import sys

            robot_dir = str(BASE_DIR / "robot")
            if robot_dir not in sys.path:
                sys.path.insert(0, robot_dir)
            from move_arm import (
                Bus,
                REG_ACCELERATION,
                REG_GOAL_SPEED,
                REG_TORQUE_ENABLE,
            )

            bus = Bus(port, BAUD_RATE)
            for sid in range(1, 7):
                bus.write_reg(sid, REG_ACCELERATION, 40, 1)
                bus.write_reg(sid, REG_GOAL_SPEED, 1200, 2)
                bus.write_reg(sid, REG_TORQUE_ENABLE, 1, 1)
            self._bus = bus
            self._arm_connected = True
            self._arm_reason = f"Linked on {port}"
        except Exception as exc:
            self._bus = None
            self._arm_connected = False
            self._arm_reason = f"Serial open failed: {exc}"

    def _probe_camera(self) -> None:
        if self.camera_url:
            try:
                req = Request(self.camera_url, method="HEAD")
                with urlopen(req, timeout=1.0) as resp:
                    ok = 200 <= resp.status < 400
            except URLError:
                ok = False
            except Exception:
                ok = False
            with self._lock:
                self._camera_connected = ok
                self._camera_source = self.camera_url
                self._camera_resolution = "1280x720" if ok else None
                self._camera_fps = 30.0 if ok else 0.0
                self._camera_reason = "External MJPEG stream linked" if ok else f"Unreachable ({self.camera_url})"
            return

        if self.camera_index is not None:
            try:
                import cv2  # type: ignore

                with self._lock:
                    if self._cap is None or not self._cap.isOpened():
                        self._cap = cv2.VideoCapture(self.camera_index)
                    if self._cap is not None and self._cap.isOpened():
                        w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1280)
                        h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 720)
                        fps = float(self._cap.get(cv2.CAP_PROP_FPS) or 30.0)
                        self._camera_connected = True
                        self._camera_source = f"camera:{self.camera_index}"
                        self._camera_resolution = f"{w}x{h}"
                        self._camera_fps = round(fps, 1)
                        self._camera_reason = f"Local camera #{self.camera_index} active"
                    else:
                        self._camera_connected = False
                        self._camera_source = f"camera:{self.camera_index}"
                        self._camera_resolution = None
                        self._camera_fps = 0.0
                        self._camera_reason = f"Camera #{self.camera_index} not detected"
            except ImportError:
                with self._lock:
                    self._camera_connected = False
                    self._camera_source = f"camera:{self.camera_index}"
                    self._camera_resolution = None
                    self._camera_fps = 0.0
                    self._camera_reason = "OpenCV not installed (camera capture unavailable)"
            return

        with self._lock:
            self._camera_connected = False
            self._camera_source = None
            self._camera_resolution = None
            self._camera_fps = 0.0
            self._camera_reason = "No POV camera linked"

    def write_pose_counts(self, counts: dict[int, int]) -> None:
        with self._lock:
            if not (self._arm_connected and self.enable_arm and self._bus is not None):
                return
            try:
                from move_arm import REG_GOAL_POSITION

                for sid, val in counts.items():
                    clamped = max(20, min(4075, int(val)))
                    self._bus.write_reg(sid, REG_GOAL_POSITION, clamped, 2)
            except Exception:
                self._arm_connected = False
                self._arm_reason = "Serial write error"

    def read_bus_health(self) -> tuple[float | None, float | None]:
        with self._lock:
            if not (self._arm_connected and self._bus is not None):
                return None, None
            try:
                raw_v = self._bus.read_reg(1, 62, 1)
                raw_t = self._bus.read_reg(1, 63, 1)
                if raw_v is not None:
                    self._arm_live_voltage = round(raw_v / 10.0, 1)
                if raw_t is not None:
                    self._arm_live_temp_c = float(raw_t)
            except Exception:
                pass
            return self._arm_live_voltage, self._arm_live_temp_c

    def read_jpeg_frame(self) -> bytes | None:
        if self.camera_index is None:
            return None
        try:
            import cv2  # type: ignore

            with self._lock:
                if self._cap is None or not self._cap.isOpened():
                    return None
                ok, frame = self._cap.read()
                if not ok:
                    return None
                encoded_ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                return bytes(buf) if encoded_ok else None
        except Exception:
            return None

    def snapshot(self) -> dict:
        self.probe(force=False)
        voltage, temp_c = self.read_bus_health()
        with self._lock:
            return {
                "arm": {
                    "connected": self._arm_connected,
                    "port": self._arm_port_detected or self.configured_arm_port or DEFAULT_PORT,
                    "port_present": self._arm_port_detected is not None,
                    "control_enabled": self.enable_arm,
                    "driver": "SO-ARM101 · STS3215",
                    "baud": BAUD_RATE,
                    "voltage_v": voltage,
                    "temp_c": temp_c,
                    "reason": self._arm_reason,
                },
                "camera": {
                    "connected": self._camera_connected,
                    "source": self._camera_source,
                    "stream_url": self.camera_url if (self.camera_url and self._camera_connected)
                    else ("/stream.mjpg" if self._camera_connected else None),
                    "resolution": self._camera_resolution,
                    "fps": self._camera_fps,
                    "fov_deg": 78,
                    "reason": self._camera_reason,
                },
            }

    def close(self) -> None:
        with self._lock:
            if self._bus is not None:
                try:
                    self._bus.close()
                except Exception:
                    pass
                self._bus = None
            if self._cap is not None:
                try:
                    self._cap.release()
                except Exception:
                    pass
                self._cap = None


class Game:
    """Thread-safe game state, telemetry model, and automated pick sequence engine."""

    def __init__(self, demo: bool, hardware: HardwareLink):
        self.demo = demo
        self.hardware = hardware
        self.home_counts = load_home_counts()
        self.lock = threading.Lock()
        self._stop_event = threading.Event()
        self._sequence_thread: threading.Thread | None = None
        self._started_at = time.monotonic()

        self.state = {
            "round": 1,
            "revision": 0,
            "phase": "ready",
            "choice": None,
            "outcome": None,
            "demo": demo,
        }

        self.joint_deg: dict[int, float] = {sid: 0.0 for sid in range(1, 7)}
        self.joint_vel: dict[int, float] = {sid: 0.0 for sid in range(1, 7)}
        self.joint_load: dict[int, float] = {sid: 0.0 for sid in range(1, 7)}

        self.sequence = {
            "status": "stationary",
            "active": False,
            "progress": 0.0,
            "stage_progress": 0.0,
            "target": None,          # "left" | "right" (player's perspective)
            "last_choice": None,
            "confidence": 0.5,
            "belief_left": 0.5,
            "run_count": 0,
            "elapsed_s": 0.0,
            "total_s": 4.85,
            "torque_state": "STANDBY",
        }

        self.end_effector = {
            "pov_x": 0.0,            # -1 (image left / player right) .. +1 (image right / player left)
            "pov_y": 0.22,           # -1 (top) .. +1 (bottom)
            "pan_deg": 0.0,
            "reach_pct": 18.0,
            "height_pct": 24.0,
            "tapping": False,
        }

        self.stats = {
            "total_runs": 0,
            "left_picks": 0,
            "right_picks": 0,
            "last_duration_s": None,
        }
        self.history: list[dict] = []

    def _counts_for_deg(self, offsets: dict[int, float]) -> dict[int, int]:
        return {
            sid: max(20, min(4075, int(round(self.home_counts[sid] + offsets[sid] * COUNTS_PER_DEG))))
            for sid in range(1, 7)
        }

    def snapshot(self) -> dict:
        hw = self.hardware.snapshot()
        with self.lock:
            counts = self._counts_for_deg(self.joint_deg)
            joints_out = []
            for meta in JOINTS:
                sid = meta["id"]
                joints_out.append({
                    "id": sid,
                    "key": meta["key"],
                    "label": meta["label"],
                    "offset_deg": round(self.joint_deg[sid], 1),
                    "abs_deg": round(counts[sid] / COUNTS_PER_DEG, 1),
                    "counts": counts[sid],
                    "home_counts": self.home_counts[sid],
                    "min_deg": meta["min_deg"],
                    "max_deg": meta["max_deg"],
                    "velocity_dps": round(self.joint_vel[sid], 1),
                    "load_pct": round(self.joint_load[sid], 1),
                })

            status = self.sequence["status"]
            stage_info = STAGE_META.get(status, STAGE_META["stationary"])

            return {
                **self.state,
                "server_time": datetime.now(timezone.utc).isoformat(),
                "uptime_s": round(time.monotonic() - self._started_at, 1),
                "hardware": hw,
                "sequence": {
                    **self.sequence,
                    "label": stage_info["label"],
                    "headline": stage_info["headline"],
                    "detail": stage_info["detail"],
                },
                "telemetry": {
                    "source": "live" if hw["arm"]["connected"] else "simulated",
                    "joints": joints_out,
                    "end_effector": dict(self.end_effector),
                    "bus": {
                        "voltage_v": hw["arm"]["voltage_v"],
                        "temp_c": hw["arm"]["temp_c"],
                        "torque_state": (
                            self.sequence["torque_state"]
                            if hw["arm"]["connected"]
                            else ("SIM ENGAGED" if self.sequence["active"] else "OFFLINE")
                        ),
                        "baud": hw["arm"]["baud"],
                    },
                },
                "stats": dict(self.stats),
                "history": list(self.history),
            }

    def trigger_pick_sequence(self) -> dict:
        with self.lock:
            if self.sequence["active"]:
                raise Conflict("Pick sequence is already running.")

            target = random.choice(["left", "right"])
            confidence = round(random.uniform(0.84, 0.98), 2)
            run_id = self.stats["total_runs"] + 1

            self.sequence.update({
                "status": "lifting",
                "active": True,
                "progress": 0.0,
                "stage_progress": 0.0,
                "target": None,  # Revealed once locked
                "confidence": 0.5,
                "belief_left": 0.5,
                "run_count": run_id,
                "elapsed_s": 0.0,
                "torque_state": "ENGAGED",
            })
            self.state.update({
                "phase": "picking",
                "choice": None,
                "outcome": None,
                "revision": self.state["revision"] + 1,
            })

            thread = threading.Thread(
                target=self._run_sequence,
                args=(run_id, target, confidence),
                daemon=True,
            )
            self._sequence_thread = thread
            thread.start()

        return self.snapshot()

    def _run_sequence(self, run_id: int, target: str, confidence: float) -> None:
        """Drive smooth 50Hz kinematic sequence: stationary -> lift -> scan -> lock -> pick -> return."""
        t_start = time.monotonic()
        dt = 0.02

        # Player perspective (PRD Section 4):
        # Player's LEFT hand appears on camera RIGHT (+pan, +pov_x).
        # Player's RIGHT hand appears on camera LEFT (-pan, -pov_x).
        side_sign = 1.0 if target == "left" else -1.0
        target_pan = 32.0 * side_sign
        target_pov_x = 0.56 * side_sign

        home_pose = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0}
        ready_pose = {1: 0.0, 2: -14.0, 3: 13.0, 4: -10.0, 5: 0.0, 6: 8.0}
        lock_pose = {1: target_pan, 2: -12.0, 3: 11.0, 4: -8.0, 5: 10.0 * side_sign, 6: 12.0}
        tap_pose = {1: target_pan, 2: 14.0, 3: -12.0, 4: 18.0, 5: 6.0 * side_sign, 6: -8.0}

        durations = {
            "lifting": 0.75,
            "scanning": 1.35,
            "locking": 0.55,
            "picking": 1.25,
            "returning": 0.95,
        }
        total_s = sum(durations.values())
        scan_phase_offset = random.choice([0.0, math.pi])

        prev_pose = dict(home_pose)
        recorded_pick = False

        def apply_step(
            status: str,
            stage_t: float,
            pose: dict[int, float],
            pov_x: float,
            pov_y: float,
            reach_pct: float,
            height_pct: float,
            belief_left: float,
            revealed_target: str | None,
            conf: float,
            tapping: bool,
        ) -> None:
            nonlocal prev_pose
            elapsed = time.monotonic() - t_start
            vels = {sid: (pose[sid] - prev_pose[sid]) / dt for sid in range(1, 7)}
            loads = {
                sid: min(
                    95.0,
                    abs(pose[sid]) * 0.45 + abs(vels[sid]) * 0.35 + (14.0 if tapping and sid in (2, 3, 4) else 4.0),
                )
                for sid in range(1, 7)
            }
            prev_pose = dict(pose)

            counts = self._counts_for_deg(pose)
            self.hardware.write_pose_counts(counts)

            with self.lock:
                self.joint_deg = dict(pose)
                self.joint_vel = vels
                self.joint_load = loads
                self.sequence.update({
                    "status": status,
                    "active": True,
                    "progress": round(min(1.0, elapsed / total_s), 3),
                    "stage_progress": round(max(0.0, min(1.0, stage_t)), 3),
                    "target": revealed_target,
                    "confidence": round(conf, 2),
                    "belief_left": round(max(0.05, min(0.95, belief_left)), 2),
                    "elapsed_s": round(elapsed, 2),
                    "total_s": round(total_s, 2),
                    "torque_state": "ENGAGED",
                })
                self.end_effector = {
                    "pov_x": round(pov_x, 3),
                    "pov_y": round(pov_y, 3),
                    "pan_deg": round(pose[1], 1),
                    "reach_pct": round(reach_pct, 1),
                    "height_pct": round(height_pct, 1),
                    "tapping": tapping,
                }

        try:
            # Stage 1: Lifting from stationary home pose
            stage_start = time.monotonic()
            while not self._stop_event.is_set():
                u = (time.monotonic() - stage_start) / durations["lifting"]
                if u >= 1.0:
                    break
                pose = lerp_pose(home_pose, ready_pose, u)
                s = smoothstep(u)
                apply_step(
                    "lifting", u, pose,
                    pov_x=0.0, pov_y=lerp(0.22, -0.08, s),
                    reach_pct=lerp(18.0, 44.0, s), height_pct=lerp(24.0, 74.0, s),
                    belief_left=0.5, revealed_target=None, conf=0.5, tapping=False,
                )
                time.sleep(dt)

            # Stage 2: Scanning left & right hand zones
            stage_start = time.monotonic()
            scan_end_pose = dict(ready_pose)
            while not self._stop_event.is_set():
                u = (time.monotonic() - stage_start) / durations["scanning"]
                if u >= 1.0:
                    break
                wave = math.sin(2.0 * math.pi * 1.35 * u + scan_phase_offset)
                envelope = math.sin(math.pi * min(1.0, u))
                pan = 28.0 * wave * (0.45 + 0.55 * envelope)
                pose = {
                    1: pan,
                    2: -14.0 + 3.0 * math.cos(4.0 * math.pi * u),
                    3: 13.0 - 2.5 * math.cos(4.0 * math.pi * u),
                    4: -10.0 + 4.0 * math.sin(2.0 * math.pi * u),
                    5: 14.0 * wave,
                    6: 8.0 + 5.0 * abs(wave),
                }
                scan_end_pose = pose
                pov_x = (pan / 32.0) * 0.56
                belief = 0.5 + 0.32 * math.sin(2.0 * math.pi * 1.35 * u + scan_phase_offset)
                apply_step(
                    "scanning", u, pose,
                    pov_x=pov_x, pov_y=-0.05 + 0.04 * math.cos(4.0 * math.pi * u),
                    reach_pct=48.0 + 6.0 * abs(wave), height_pct=72.0,
                    belief_left=belief, revealed_target=None,
                    conf=0.52 + 0.16 * abs(wave), tapping=False,
                )
                time.sleep(dt)

            # Stage 3: Locking onto randomly chosen target
            stage_start = time.monotonic()
            start_pov_x = (scan_end_pose[1] / 32.0) * 0.56
            target_belief = confidence if target == "left" else (1.0 - confidence)
            while not self._stop_event.is_set():
                u = (time.monotonic() - stage_start) / durations["locking"]
                if u >= 1.0:
                    break
                s = smoothstep(u)
                pose = lerp_pose(scan_end_pose, lock_pose, u)
                apply_step(
                    "locking", u, pose,
                    pov_x=lerp(start_pov_x, target_pov_x, s),
                    pov_y=lerp(-0.05, -0.02, s),
                    reach_pct=lerp(50.0, 64.0, s), height_pct=lerp(72.0, 68.0, s),
                    belief_left=lerp(0.5, target_belief, s),
                    revealed_target=target, conf=lerp(0.65, confidence, s), tapping=False,
                )
                time.sleep(dt)

            # Stage 4: Picking / tapping selected fist (descend -> hold tap -> clear)
            stage_start = time.monotonic()
            while not self._stop_event.is_set():
                u = (time.monotonic() - stage_start) / durations["picking"]
                if u >= 1.0:
                    break
                if u < 0.36:
                    sub = u / 0.36
                    pose = lerp_pose(lock_pose, tap_pose, sub)
                    s = smoothstep(sub)
                    tapping = sub > 0.72
                    pov_y = lerp(-0.02, 0.16, s)
                    reach = lerp(64.0, 92.0, s)
                    height = lerp(68.0, 28.0, s)
                elif u < 0.72:
                    pose = dict(tap_pose)
                    tapping = True
                    pov_y = 0.16
                    reach = 92.0
                    height = 28.0
                    if not recorded_pick:
                        recorded_pick = True
                        with self.lock:
                            self.state.update({
                                "phase": "reveal",
                                "choice": target,
                                "revision": self.state["revision"] + 1,
                            })
                            self.sequence["last_choice"] = target
                else:
                    sub = (u - 0.72) / 0.28
                    pose = lerp_pose(tap_pose, lock_pose, sub)
                    s = smoothstep(sub)
                    tapping = False
                    pov_y = lerp(0.16, -0.04, s)
                    reach = lerp(92.0, 60.0, s)
                    height = lerp(28.0, 68.0, s)

                apply_step(
                    "picking", u, pose,
                    pov_x=target_pov_x, pov_y=pov_y,
                    reach_pct=reach, height_pct=height,
                    belief_left=target_belief, revealed_target=target,
                    conf=confidence, tapping=tapping,
                )
                time.sleep(dt)

            # Stage 5: Returning smoothly to stationary home pose
            stage_start = time.monotonic()
            while not self._stop_event.is_set():
                u = (time.monotonic() - stage_start) / durations["returning"]
                if u >= 1.0:
                    break
                s = smoothstep(u)
                pose = lerp_pose(lock_pose, home_pose, u)
                apply_step(
                    "returning", u, pose,
                    pov_x=lerp(target_pov_x, 0.0, s),
                    pov_y=lerp(-0.04, 0.22, s),
                    reach_pct=lerp(60.0, 18.0, s),
                    height_pct=lerp(68.0, 24.0, s),
                    belief_left=target_belief, revealed_target=target,
                    conf=confidence, tapping=False,
                )
                time.sleep(dt)
        finally:
            total_elapsed = round(time.monotonic() - t_start, 2)
            home_counts = self._counts_for_deg(home_pose)
            self.hardware.write_pose_counts(home_counts)
            mode_label = "live" if self.hardware.snapshot()["arm"]["connected"] else "simulated"
            with self.lock:
                self.joint_deg = dict(home_pose)
                self.joint_vel = {sid: 0.0 for sid in range(1, 7)}
                self.joint_load = {sid: 0.0 for sid in range(1, 7)}
                self.end_effector = {
                    "pov_x": 0.0,
                    "pov_y": 0.22,
                    "pan_deg": 0.0,
                    "reach_pct": 18.0,
                    "height_pct": 24.0,
                    "tapping": False,
                }
                self.stats["total_runs"] += 1
                if target == "left":
                    self.stats["left_picks"] += 1
                else:
                    self.stats["right_picks"] += 1
                self.stats["last_duration_s"] = total_elapsed

                self.history.insert(0, {
                    "run_id": run_id,
                    "choice": target,
                    "confidence": confidence,
                    "duration_s": total_elapsed,
                    "mode": mode_label,
                    "timestamp": datetime.now().strftime("%H:%M:%S"),
                })
                del self.history[12:]

                self.sequence.update({
                    "status": "stationary",
                    "active": False,
                    "progress": 1.0,
                    "stage_progress": 1.0,
                    "target": target,
                    "last_choice": target,
                    "confidence": confidence,
                    "belief_left": round(confidence if target == "left" else (1.0 - confidence), 2),
                    "elapsed_s": total_elapsed,
                    "torque_state": "STANDBY",
                })
                self.state.update({
                    "round": self.state["round"] + 1,
                    "phase": "ready",
                    "choice": target,
                    "revision": self.state["revision"] + 1,
                })

    def apply(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        event = data.get("event")
        if not isinstance(event, str):
            raise ValueError("An event name is required.")
        if event == "trigger_pick":
            return self.trigger_pick_sequence()
        with self.lock:
            state = self.state
            if data.get("round") != state["round"] or data.get("revision") != state["revision"]:
                raise Conflict("Round state changed. Read /state before sending another event.")
            if event == "reset":
                state.update(round=state["round"] + 1, phase="ready", choice=None, outcome=None)
            else:
                next_phase = TRANSITIONS.get((state["phase"], event))
                if next_phase is None:
                    raise Conflict(f"{event} is out of order for phase {state['phase']}.")
                if event == "picked":
                    choice = data.get("choice")
                    if choice not in ("left", "right"):
                        raise ValueError("choice must be left or right.")
                    state["choice"] = choice
                    self.sequence["last_choice"] = choice
                    self.sequence["target"] = choice
                if event == "reveal":
                    visible = data.get("duck_visible")
                    if not isinstance(visible, bool):
                        raise ValueError("duck_visible must be a boolean.")
                    state["outcome"] = "correct" if visible else "wrong"
                state["phase"] = next_phase
            state["revision"] += 1
        return self.snapshot()

    def stop(self) -> None:
        self._stop_event.set()
        self.hardware.close()


STATIC_ROUTES = {
    "/": ("index.html", "text/html"),
    "/index.html": ("index.html", "text/html"),
    "/styles.css": ("styles.css", "text/css"),
    "/app.js": ("app.js", "application/javascript"),
}


def make_handler(game: Game):
    class Handler(BaseHTTPRequestHandler):
        def response(self, code: int, value, content_type: str = "application/json") -> None:
            if content_type == "application/json":
                body = json.dumps(value).encode("utf-8")
            elif isinstance(value, bytes):
                body = value
            else:
                body = str(value).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def allowed_host(self) -> bool:
            port = self.server.server_port
            return self.headers.get("Host") in (f"localhost:{port}", f"127.0.0.1:{port}")

        def do_GET(self) -> None:
            if not self.allowed_host():
                self.response(403, {"error": "Use the printed local URL."})
                return

            path = self.path.split("?", 1)[0]
            if path in STATIC_ROUTES:
                filename, ctype = STATIC_ROUTES[path]
                file_path = WEB_DIR / filename
                if not file_path.exists():
                    self.response(500, {"error": f"Missing frontend asset: {filename}"})
                    return
                self.response(200, file_path.read_bytes(), ctype)
                return

            if path == "/state":
                self.response(200, game.snapshot())
                return

            if path == "/stream.mjpg":
                self._serve_mjpeg()
                return

            self.response(404, {"error": "Unknown route."})

        def _serve_mjpeg(self) -> None:
            hw = game.hardware.snapshot()
            if not hw["camera"]["connected"]:
                self.response(503, {"error": "POV camera is not connected."})
                return

            # Proxy external MJPEG stream if --camera-url was configured
            if game.hardware.camera_url:
                try:
                    with urlopen(game.hardware.camera_url, timeout=3) as upstream:
                        self.send_response(200)
                        ct = upstream.headers.get("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                        self.send_header("Content-Type", ct)
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        while not game._stop_event.is_set():
                            chunk = upstream.read(8192)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            self.wfile.flush()
                except Exception:
                    pass
                return

            # Local OpenCV MJPEG stream
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while not game._stop_event.is_set():
                    jpeg = game.hardware.read_jpeg_frame()
                    if jpeg is None:
                        time.sleep(0.05)
                        continue
                    header = (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        + f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii")
                    )
                    self.wfile.write(header + jpeg + b"\r\n")
                    self.wfile.flush()
                    time.sleep(1.0 / 30.0)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self) -> None:
            if not self.allowed_host():
                self.response(403, {"error": "Use the printed local URL."})
                return
            origin = self.headers.get("Origin")
            if origin is not None and origin != f"http://{self.headers['Host']}":
                self.response(403, {"error": "External browser origins cannot send events."})
                return

            path = self.path.split("?", 1)[0]
            if path == "/trigger":
                try:
                    self.response(200, game.trigger_pick_sequence())
                except Conflict as error:
                    self.response(409, {"error": str(error)})
                return

            if path != "/event":
                self.response(404, {"error": "Unknown route."})
                return

            if self.headers.get_content_type() != "application/json":
                self.response(415, {"error": "Send application/json."})
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096:
                    raise ValueError("Invalid event size.")
                data = json.loads(self.rfile.read(length))
                self.response(200, game.apply(data))
            except Conflict as error:
                self.response(409, {"error": str(error)})
            except (ValueError, UnicodeError) as error:
                self.response(400, {"error": str(error)})

        def log_message(self, *_):
            pass

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8767, help="Local browser port (default 8767).")
    parser.add_argument("--live", action="store_true", help="Wait for events from an external robot process.")
    parser.add_argument("--arm-port", default=None, help="Explicit SO-ARM101 serial port.")
    parser.add_argument("--enable-arm", action="store_true", help="Enable sending servo commands to a connected arm.")
    parser.add_argument("--camera-url", default=None, help="External MJPEG POV camera stream URL.")
    parser.add_argument("--camera-index", type=int, default=None, help="Local OpenCV camera index.")
    args = parser.parse_args()

    hardware = HardwareLink(
        arm_port=args.arm_port,
        enable_arm=args.enable_arm,
        camera_url=args.camera_url,
        camera_index=args.camera_index,
    )
    game = Game(demo=not args.live, hardware=hardware)

    with ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(game)) as server:
        print(f"PekingClaw · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            game.stop()


if __name__ == "__main__":
    main()

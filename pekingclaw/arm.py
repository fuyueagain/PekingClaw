"""SO-ARM101 access (via LeRobot) plus a mock arm, and the motion controller."""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from pathlib import Path

log = logging.getLogger("pekingclaw.arm")

JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"]
Pose = dict[str, float]

POSES_FILE = Path(__file__).resolve().parent.parent / "config" / "poses.json"
REQUIRED_POSES = ["home", "left_hover", "left_tap", "right_hover", "right_tap"]
OPTIONAL_POSES = ["cheer", "sad"]


# --------------------------------------------------------------------------- arms
class MockArm:
    """Fake arm for testing without hardware."""

    def __init__(self):
        self.state: Pose = {j: 0.0 for j in JOINTS}
        self.state["gripper"] = 20.0

    def connect(self):
        log.info("[mock] connected")

    def disconnect(self):
        log.info("[mock] disconnected")

    def read(self) -> Pose:
        return dict(self.state)

    def write(self, pose: Pose):
        self.state.update(pose)

    def torque(self, on: bool):
        log.info("[mock] torque %s", "on" if on else "off")


def _import_so101():
    errors = []
    for mod in ("lerobot.robots.so101_follower", "lerobot.robots.so_follower"):
        try:
            m = __import__(mod, fromlist=["SO101Follower", "SO101FollowerConfig"])
            return m.SO101FollowerConfig, m.SO101Follower
        except (ImportError, AttributeError) as e:  # pragma: no cover - depends on install
            errors.append(f"{mod}: {e}")
    raise ImportError("Could not import SO-ARM101 driver from LeRobot. Install with "
                      "`pip install 'lerobot[feetech]'`.\n" + "\n".join(errors))


class LeRobotArm:
    """Real SO-ARM101 follower arm through LeRobot. Positions are in degrees (gripper 0-100)."""

    def __init__(self, port: str, robot_id: str, max_relative_target: float | None = 10.0):
        cfg_cls, robot_cls = _import_so101()
        kwargs = dict(port=port, id=robot_id, use_degrees=True)
        if max_relative_target:
            kwargs["max_relative_target"] = max_relative_target
        try:
            cfg = cfg_cls(**kwargs)
        except TypeError:  # older LeRobot without use_degrees
            kwargs.pop("use_degrees")
            log.warning("This LeRobot version has no use_degrees; using its default units.")
            cfg = cfg_cls(**kwargs)
        self.robot = robot_cls(cfg)

    def connect(self):
        self.robot.connect()

    def disconnect(self):
        self.robot.disconnect()

    def read(self) -> Pose:
        obs = self.robot.get_observation()
        return {j: float(obs[f"{j}.pos"]) for j in JOINTS}

    def write(self, pose: Pose):
        self.robot.send_action({f"{j}.pos": float(v) for j, v in pose.items()})

    def torque(self, on: bool):
        (self.robot.bus.enable_torque if on else self.robot.bus.disable_torque)()


# --------------------------------------------------------------------------- poses
def load_poses(path: Path = POSES_FILE) -> dict[str, Pose]:
    with open(path, encoding="utf-8") as f:
        poses = json.load(f)
    missing = [p for p in REQUIRED_POSES if p not in poses]
    if missing:
        raise ValueError(f"{path} is missing poses: {missing}. Run `python -m pekingclaw.record_poses`.")
    return poses


def _lerp(a: Pose, b: Pose, s: float) -> Pose:
    return {j: a[j] + (b.get(j, a[j]) - a[j]) * s for j in a}


def _offset(base: Pose, **deltas: float) -> Pose:
    p = dict(base)
    for j, d in deltas.items():
        p[j] = p[j] + d
    if "gripper" in p:
        p["gripper"] = max(0.0, min(100.0, p["gripper"]))
    return p


# --------------------------------------------------------------------------- controller
class Controller:
    """Runs one motion at a time on a background thread."""

    ACTIONS = ("left", "right", "celebrate", "sad", "think", "home", "torque_off")

    def __init__(self, arm, poses: dict[str, Pose], fps: int = 50, speed: float = 1.0):
        self.arm, self.poses, self.fps, self.speed = arm, poses, fps, speed
        self._q: queue.Queue[str] = queue.Queue(maxsize=1)
        self._busy = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    @property
    def busy(self) -> bool:
        return self._busy.is_set() or not self._q.empty()

    def submit(self, action: str) -> bool:
        if action not in self.ACTIONS:
            raise ValueError(action)
        if self.busy:
            return False
        self._q.put_nowait(action)
        return True

    def emergency_stop(self):
        """Abort current motion and release torque."""
        self._stop.set()
        try:
            self.arm.torque(False)
        except Exception:  # noqa: BLE001
            log.exception("torque off failed")

    def close(self):
        self._q.put(None)  # type: ignore[arg-type]

    # ---- internals
    def _worker(self):
        while True:
            action = self._q.get()
            if action is None:
                return
            self._busy.set()
            self._stop.clear()
            try:
                if action != "torque_off":
                    self.arm.torque(True)
                getattr(self, f"_do_{action}")()
            except _Aborted:
                log.warning("motion aborted")
            except Exception:  # noqa: BLE001
                log.exception("motion %s failed", action)
            finally:
                self._busy.clear()

    def _sleep(self, t: float):
        end = time.monotonic() + t / self.speed
        while time.monotonic() < end:
            if self._stop.is_set():
                raise _Aborted
            time.sleep(0.01)

    def _move(self, target: Pose, duration: float):
        start = self.arm.read()
        n = max(1, int(duration / self.speed * self.fps))
        for i in range(1, n + 1):
            if self._stop.is_set():
                raise _Aborted
            s = i / n
            s = s * s * (3 - 2 * s)  # smoothstep easing
            self.arm.write(_lerp(start, target, s))
            time.sleep(1.0 / self.fps)

    # ---- motions
    def _do_home(self):
        self._move(self.poses["home"], 1.2)

    def _do_torque_off(self):
        self._move(self.poses["home"], 1.2)
        self.arm.torque(False)

    def _do_think(self):
        P = self.poses
        mid = _lerp(P["left_hover"], P["right_hover"], 0.5)
        self._move(mid, 1.0)
        for side in ("left_hover", "right_hover"):
            self._move(_lerp(mid, P[side], 0.35), 0.5)
            self._sleep(0.25)
        self._move(mid, 0.4)

    def _tap(self, side: str):
        P = self.poses
        self._do_think()
        self._move(P[f"{side}_hover"], 1.0)
        self._sleep(0.2)
        self._move(P[f"{side}_tap"], 0.4)  # slow, gentle descent
        self._sleep(0.15)
        self._move(P[f"{side}_hover"], 0.35)
        self._sleep(0.3)
        self._move(P["home"], 1.2)

    def _do_left(self):
        self._tap("left")

    def _do_right(self):
        self._tap("right")

    def _do_celebrate(self):
        P = self.poses
        up = P.get("cheer", P["home"])
        self._move(up, 0.8)
        for k in range(3):
            self._move(_offset(up, wrist_roll=+25, gripper=+30), 0.25)
            self._move(_offset(up, wrist_roll=-25, gripper=-15), 0.25)
        for k in range(2):
            self._move(_offset(up, shoulder_pan=+10), 0.3)
            self._move(_offset(up, shoulder_pan=-10), 0.3)
        self._move(P["home"], 1.0)

    def _do_sad(self):
        P = self.poses
        down = P.get("sad", _offset(P["home"], wrist_flex=-20))
        self._move(down, 2.0)  # slow droop
        for k in range(2):
            self._move(_offset(down, shoulder_pan=+8), 0.6)
            self._move(_offset(down, shoulder_pan=-8), 0.6)
        self._move(down, 0.5)
        self._sleep(1.0)
        self._move(P["home"], 1.8)


class _Aborted(Exception):
    pass

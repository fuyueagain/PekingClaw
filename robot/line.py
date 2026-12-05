"""Teach a start/end pose, then sweep the gripper along that line back and forth.

Auto mode (no keys needed - pose the arm by hand, it detects when you hold still):
    python line.py auto [cycles] [seconds_per_pass]

Manual modes:
    python line.py teach   # press Enter at each pose
    python line.py run [cycles] [seconds_per_pass]

The gripper travels between the two recorded poses with cosine easing.
Delete line.json to teach new endpoints.
"""

import json
import math
import os
import subprocess
import sys
import time

from move_arm import (
    Bus,
    REG_ACCELERATION,
    REG_GOAL_POSITION,
    REG_GOAL_SPEED,
    REG_PRESENT_POSITION,
    REG_TORQUE_ENABLE,
)

PORT = "/dev/tty.usbmodem5B790812561"
LINE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "line.json")

bus = Bus(PORT)


def say(text: str) -> None:
    subprocess.Popen(["say", text])


def read_pose() -> dict[str, int]:
    pose = {}
    for sid in range(1, 7):
        pos = bus.read_reg(sid, REG_PRESENT_POSITION, 2)
        if pos is not None:
            pose[str(sid)] = pos
    return pose


def wait_until_still(timeout: float = 25.0, settle: float = 1.2, tol: int = 20) -> dict:
    """Wait until the hand-posed arm stops moving, return that pose."""
    t_start = time.time()
    prev = read_pose()
    last_change = time.time()
    while time.time() - t_start < timeout:
        time.sleep(0.1)
        cur = read_pose()
        if max(abs(cur[k] - prev[k]) for k in cur) > tol:
            last_change = time.time()
        prev = cur
        if time.time() - last_change > settle:
            return cur
    return prev


def apply_pose(pose: dict, frac: float, start: dict) -> None:
    """Write every joint at start + frac * (pose - start)."""
    for sid_s, target in pose.items():
        base = start[sid_s]
        value = int(round(base + frac * (target - base)))
        bus.write_reg(int(sid_s), REG_GOAL_POSITION, max(20, min(4075, value)), 2)


def arm_ready() -> None:
    for sid in range(1, 7):
        bus.write_reg(sid, REG_ACCELERATION, 40, 1)
        bus.write_reg(sid, REG_GOAL_SPEED, 1500, 2)
        bus.write_reg(sid, REG_TORQUE_ENABLE, 1, 1)


def wait_until_moved(start: dict, min_change: int = 80, timeout: float = 30.0) -> bool:
    """Wait until the pose differs from start by at least min_change counts."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        cur = read_pose()
        if max(abs(cur[k] - start[k]) for k in start) >= min_change:
            return True
        time.sleep(0.1)
    return False


def teach() -> None:
    print("Torque off - the arm will be loose. Hold it so it does not drop.")
    for sid in range(1, 7):
        bus.write_reg(sid, REG_TORQUE_ENABLE, 0, 1)

    input("Pose the arm at the START of the line (raised), then press Enter: ")
    start = read_pose()
    input("Pose the arm at the END of the line, then press Enter: ")
    end = read_pose()

    with open(LINE_FILE, "w") as f:
        json.dump({"start": start, "end": end}, f, indent=2)
    print("Saved to line.json")
    for sid in range(1, 7):
        bus.write_reg(sid, REG_TORQUE_ENABLE, 1, 1)
        bus.write_reg(sid, REG_GOAL_POSITION, start[str(sid)], 2)


def auto_teach() -> tuple[dict, dict]:
    print("Torque off. Hold the arm, pose it at the START (raised).")
    for sid in range(1, 7):
        bus.write_reg(sid, REG_TORQUE_ENABLE, 0, 1)
    say("Release. Pose the arm at the start of the line.")

    start = wait_until_still()
    say("Start recorded. Move the arm to the end of the line.")
    print("Start recorded:", start)

    if not wait_until_moved(start):
        say("No movement. Try again.")
        sys.exit("Arm never moved after the start was recorded - nothing to sweep.")

    end = wait_until_still()
    print("End recorded:", end)

    delta = max(abs(end[k] - start[k]) for k in start)
    print("Largest joint change:", delta, "counts")
    if delta < 80:
        say("No movement detected. Hold the arm and try again.")
        sys.exit("No movement between the two poses - the arm was not posed by hand. "
                 "Hold the arm, keep it steady at the start, then move it to the end.")

    say("End recorded. Running.")

    with open(LINE_FILE, "w") as f:
        json.dump({"start": start, "end": end}, f, indent=2)
    return start, end


def load_line() -> tuple[dict, dict]:
    if not os.path.exists(LINE_FILE):
        sys.exit("No line.json yet - run: python line.py auto")
    with open(LINE_FILE) as f:
        data = json.load(f)
    return data["start"], data["end"]


def run(cycles: int, seconds: float, start=None, end=None) -> None:
    if start is None:
        start, end = load_line()
    arm_ready()

    print("Matching start pose")
    apply_pose(start, 0.0, start)
    time.sleep(1.5)

    for cycle in range(cycles):
        for direction in (1.0, 0.0):
            print(f"  pass {cycle + 1}: {'forward' if direction else 'back'}")
            t0 = time.time()
            while (t := time.time() - t0) < seconds:
                frac = 0.5 - 0.5 * math.cos(math.pi * min(1.0, t / seconds))
                apply_pose(end, frac if direction else 1.0 - frac, start)
                time.sleep(0.02)

    apply_pose(start, 0.0, start)
    time.sleep(0.5)
    print("Done.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    cycles = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    secs = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0

    if cmd == "teach":
        teach()
    elif cmd == "run":
        run(cycles, secs)
    elif cmd == "auto":
        start, end = auto_teach()
        run(cycles, secs, start, end)
    else:
        print(__doc__)
    bus.close()

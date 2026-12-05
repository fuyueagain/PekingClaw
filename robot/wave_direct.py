"""SO-ARM101 wave demo, direct servo driver (no lerobot needed).

Usage:
  python wave_direct.py            # interactive: type 'wave', 'big', 'q'
  python wave_direct.py wave       # one wave, then exit
"""

import math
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
COUNTS_PER_DEG = 4096 / 360
JOINTS = {1: "base", 2: "shoulder", 3: "elbow", 4: "wrist_flex", 5: "wrist_roll", 6: "gripper"}

bus = Bus(PORT)
home = {}
for sid in JOINTS:
    pos = bus.read_reg(sid, REG_PRESENT_POSITION, 2)
    if pos is not None:
        home[sid] = pos
for sid, pos in home.items():
    bus.write_reg(sid, REG_ACCELERATION, 25, 1)
    bus.write_reg(sid, REG_GOAL_SPEED, 800, 2)
    bus.write_reg(sid, REG_TORQUE_ENABLE, 1, 1)
    bus.write_reg(sid, REG_GOAL_POSITION, pos, 2)


def target(sid: int, offset_deg: float) -> None:
    pos = home[sid] + int(offset_deg * COUNTS_PER_DEG)
    bus.write_reg(sid, REG_GOAL_POSITION, max(20, min(4075, pos)), 2)


def wave(cycles: int = 2, amp: float = 35.0, hz: float = 0.9) -> None:
    """Elbow swings side to side, wrist follows - a normal human wave."""
    t0 = time.time()
    duration = cycles / hz
    while (t := time.time() - t0) < duration:
        s = math.sin(2 * math.pi * hz * t)
        target(3, -amp + amp * s * 0.6)  # elbow: raise arm a bit, swing
        target(5, 40 * s)                # wrist_roll: the actual waving hand
        time.sleep(0.02)
    for sid in (3, 5):
        target(sid, 0)
    time.sleep(0.4)


def big_wave() -> None:
    target(2, -20)  # lift arm up
    time.sleep(0.8)
    wave(cycles=3, amp=45)
    target(2, 0)
    time.sleep(0.5)


if __name__ == "__main__":
    print("Ready. Arm holds its current pose.")
    if len(sys.argv) > 1:
        {"wave": wave, "big": big_wave}[sys.argv[1]]()
        print("Done.")
    else:
        while True:
            cmd = input("> ").strip().lower()
            if cmd in ("q", "quit", "exit"):
                break
            if cmd == "wave":
                wave()
            elif cmd == "big":
                big_wave()
            elif cmd:
                print("commands: wave | big | q")
    bus.close()

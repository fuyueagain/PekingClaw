"""SO-ARM101: stand up, then sweep the arm back and forth along a line in X.

Usage: python x_sweep.py [cycles]

Motion:
  1. Stand up: shoulder lifts, elbow straightens -> arm held out in front.
  2. Sweep: base pans smoothly left/right (sinusoid), end effector travels
     back and forth along a horizontal line in front of the robot.
  3. Return to the starting pose.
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

PORT = sys.argv[2] if len(sys.argv) > 2 else "/dev/tty.usbmodem5B790812561"
CYCLES = int(sys.argv[1]) if len(sys.argv) > 1 else 3
COUNTS_PER_DEG = 4096 / 360

SWEEP_AMPLITUDE_DEG = 35.0
SWEEP_HZ = 0.4

bus = Bus(PORT)

home = {}
for sid in range(1, 7):
    pos = bus.read_reg(sid, REG_PRESENT_POSITION, 2)
    if pos is not None:
        home[sid] = pos
        bus.write_reg(sid, REG_ACCELERATION, 25, 1)
        bus.write_reg(sid, REG_GOAL_SPEED, 700, 2)
        bus.write_reg(sid, REG_TORQUE_ENABLE, 1, 1)
        bus.write_reg(sid, REG_GOAL_POSITION, pos, 2)


def set_joint(sid: int, offset_deg: float) -> None:
    """Move servo sid to home + offset_deg, clamped to the servo's limits."""
    pos = home[sid] + int(offset_deg * COUNTS_PER_DEG)
    bus.write_reg(sid, REG_GOAL_POSITION, max(20, min(4075, pos)), 2)


def stand_up() -> None:
    print("Standing up...")
    # Smooth ramp to avoid a jerk: 0 -> target over ~1s
    targets = {2: -10.0, 3: 8.0, 4: -8.0}  # shoulder up, elbow out, wrist level
    for step in range(20):
        frac = (step + 1) / 20
        for sid, deg in targets.items():
            set_joint(sid, deg * frac)
        time.sleep(0.05)


def sweep() -> None:
    print(f"Sweeping +/-{SWEEP_AMPLITUDE_DEG:.0f} deg, {CYCLES} cycles...")
    duration = CYCLES / SWEEP_HZ
    t0 = time.time()
    while (t := time.time() - t0) < duration:
        set_joint(1, SWEEP_AMPLITUDE_DEG * math.sin(2 * math.pi * SWEEP_HZ * t))
        time.sleep(0.02)
    set_joint(1, 0)
    time.sleep(0.5)


try:
    stand_up()
    sweep()
    print("Returning to start...")
    for sid in home:
        set_joint(sid, 0)
    time.sleep(0.6)
    print("Done.")
finally:
    bus.close()

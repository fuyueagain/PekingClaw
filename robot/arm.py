"""SO-ARM101 hardcoded motion library.

Commands:
  python arm.py demo     # stand up + sweep + wave + return home
  python arm.py stand    # raise the arm
  python arm.py sweep    # sweep back and forth (4 cycles)
  python arm.py wave     # wave
  python arm.py home     # back to home pose
  python arm.py relax    # disable torque (arm goes loose)
  python arm.py          # interactive: type commands

Home pose is saved to home.json on first run and reused every time,
so the arm always starts and ends in the same place.
"""

import json
import math
import os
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
HOME_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "home.json")
COUNTS_PER_DEG = 4096 / 360

bus = Bus(PORT)


def read_all() -> dict[int, int]:
    out = {}
    for sid in range(1, 7):
        pos = bus.read_reg(sid, REG_PRESENT_POSITION, 2)
        if pos is not None:
            out[sid] = pos
    return out


def load_home() -> dict[int, int]:
    if os.path.exists(HOME_FILE):
        with open(HOME_FILE) as f:
            return {int(k): v for k, v in json.load(f).items()}
    home = read_all()
    with open(HOME_FILE, "w") as f:
        json.dump(home, f)
    print("Saved current pose as home:", home)
    return home


home = load_home()


def init() -> None:
    for sid, pos in home.items():
        bus.write_reg(sid, REG_ACCELERATION, 40, 1)
        bus.write_reg(sid, REG_GOAL_SPEED, 1500, 2)
        bus.write_reg(sid, REG_TORQUE_ENABLE, 1, 1)
        bus.write_reg(sid, REG_GOAL_POSITION, pos, 2)


def set_joint(sid: int, deg: float) -> None:
    """Move joint sid to home + deg."""
    pos = home[sid] + int(deg * COUNTS_PER_DEG)
    bus.write_reg(sid, REG_GOAL_POSITION, max(20, min(4075, pos)), 2)


def ramp(targets: dict[int, float], secs: float = 1.0) -> None:
    """Smoothly move several joints to home + deg offsets."""
    steps = max(1, int(secs / 0.02))
    for i in range(steps):
        frac = (i + 1) / steps
        for sid, deg in targets.items():
            set_joint(sid, deg * frac)
        time.sleep(0.02)


def stand() -> None:
    print("Standing up")
    ramp({2: -12, 3: 10, 4: -10}, 1.2)


def sweep(cycles: int = 4, amp: float = 40.0, hz: float = 0.8) -> None:
    print("Sweeping")
    t0 = time.time()
    while (t := time.time() - t0) < cycles / hz:
        set_joint(1, amp * math.sin(2 * math.pi * hz * t))
        time.sleep(0.02)
    set_joint(1, 0)
    time.sleep(0.3)


def wave(cycles: int = 3, amp: float = 40.0, hz: float = 1.0) -> None:
    print("Waving")
    t0 = time.time()
    while (t := time.time() - t0) < cycles / hz:
        s = math.sin(2 * math.pi * hz * t)
        set_joint(5, amp * s)
        set_joint(3, 10 + 10 * s)
        time.sleep(0.02)
    set_joint(5, 0)
    set_joint(3, 10)
    time.sleep(0.3)


def go_home(secs: float = 1.2) -> None:
    print("Home")
    ramp({sid: 0 for sid in home}, secs)


def relax() -> None:
    print("Torque off - arm is loose")
    for sid in home:
        bus.write_reg(sid, REG_TORQUE_ENABLE, 0, 1)


def demo() -> None:
    stand()
    time.sleep(0.3)
    sweep()
    wave()
    go_home()


COMMANDS = {
    "demo": demo,
    "stand": stand,
    "sweep": sweep,
    "wave": wave,
    "home": go_home,
    "relax": relax,
}

try:
    init()
    if len(sys.argv) > 1:
        COMMANDS[sys.argv[1]]()
    else:
        print("Commands:", " | ".join(COMMANDS))
        while (cmd := input("> ").strip().lower()) not in ("q", "quit", "exit"):
            if cmd in COMMANDS:
                COMMANDS[cmd]()
            elif cmd:
                print("Unknown:", cmd)
        relax()
finally:
    bus.close()

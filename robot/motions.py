"""Record hand-guided motions and play them back.

Record (arm goes loose, you get a cue, recording runs for exactly 5 s,
then it replays what you did):
    python motions.py record a [seconds] [replay_loops]

Play:
    python motions.py play a [loops] [speed]

List:
    python motions.py list

Motions are stored in ./motions/<name>.json as timestamped joint frames.
"""

import json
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

PORT = os.environ.get("PEKINGCLAW_PORT", "/dev/tty.usbmodem5B790812561")
DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "motions")



def say(text: str) -> None:
    subprocess.Popen(["say", text])


def read_pose() -> dict[str, int]:
    return {str(sid): bus.read_reg(sid, REG_PRESENT_POSITION, 2) or 0 for sid in range(1, 7)}


def torque(on: bool) -> None:
    for sid in range(1, 7):
        bus.write_reg(sid, REG_TORQUE_ENABLE, 1 if on else 0, 1)


def arm_ready() -> None:
    for sid in range(1, 7):
        bus.write_reg(sid, REG_ACCELERATION, 40, 1)
        bus.write_reg(sid, REG_GOAL_SPEED, 1800, 2)
    torque(True)


def apply(pose: dict) -> None:
    for sid_s, value in pose.items():
        bus.write_reg(int(sid_s), REG_GOAL_POSITION, max(20, min(4075, int(value))), 2)


def motion_path(name: str) -> str:
    return os.path.join(DIR, f"{name}.json")


def record(name: str, seconds: float = 5.0, replay_loops: int = 1) -> None:
    os.makedirs(DIR, exist_ok=True)
    print(f"Recording '{name}' for {seconds:.0f}s. Torque off - hold the arm.")
    torque(False)
    say(f"Recording {name}. Go.")

    frames = []
    t0 = time.time()
    while (t := time.time() - t0) < seconds:
        frames.append({"t": round(t, 4), "p": read_pose()})
        time.sleep(0.02)

    with open(motion_path(name), "w") as f:
        json.dump({"name": name, "frames": frames}, f)
    print(f"Saved {len(frames)} frames over {seconds:.1f}s -> {motion_path(name)}")
    say("Playing it back.")

    play(name, loops=replay_loops)


def play(name: str, loops: int = 1, speed: float = 1.0) -> None:
    path = motion_path(name)
    if not os.path.exists(path):
        sys.exit(f"No motion '{name}' - record it first: python motions.py record {name}")
    with open(path) as f:
        frames = json.load(f)["frames"]

    arm_ready()
    print(f"Moving to start of '{name}'")
    apply(frames[0]["p"])
    time.sleep(1.0)

    duration = frames[-1]["t"] / speed
    for loop in range(loops):
        print(f"Playing '{name}' ({loop + 1}/{loops}), {duration:.1f}s")
        t0 = time.time()
        for frame in frames:
            wait = frame["t"] / speed - (time.time() - t0)
            if wait > 0:
                time.sleep(wait)
            apply(frame["p"])
        if loop < loops - 1:
            time.sleep(0.3)
    print("Done.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "list":
        names = sorted(n[:-5] for n in os.listdir(DIR) if n.endswith(".json"))
        print("Motions:", ", ".join(names) if names else "(none)")
        sys.exit(0)
    if cmd not in ("play", "record") or len(sys.argv) < 3:
        print(__doc__)
        sys.exit(0)
    bus = Bus(PORT)
    try:
        if cmd == "record" and len(sys.argv) > 2:
            record(sys.argv[2],
                   float(sys.argv[3]) if len(sys.argv) > 3 else 5.0,
                   int(sys.argv[4]) if len(sys.argv) > 4 else 1)
        elif cmd == "play" and len(sys.argv) > 2:
            play(sys.argv[2],
                 int(sys.argv[3]) if len(sys.argv) > 3 else 1,
                 float(sys.argv[4]) if len(sys.argv) > 4 else 1.0)
    finally:
        bus.close()

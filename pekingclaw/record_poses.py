"""Interactively record the poses used by the game.

Torque is released so you can move the arm by hand; press Enter to save each pose.
"left"/"right" always mean the PLAYER's own hands (the player faces the robot,
so the player's LEFT hand is on the ROBOT's right side).
"""

from __future__ import annotations

import argparse
import json

from .arm import OPTIONAL_POSES, POSES_FILE, REQUIRED_POSES, LeRobotArm, MockArm

HINTS = {
    "home": "Neutral resting pose, arm clear of the player's hands.",
    "left_hover": "~5 cm ABOVE the player's LEFT fist (robot's right side).",
    "left_tap": "Soft tip just touching the top of the player's LEFT fist.",
    "right_hover": "~5 cm ABOVE the player's RIGHT fist (robot's left side).",
    "right_tap": "Soft tip just touching the top of the player's RIGHT fist.",
    "cheer": "(optional) Proud, raised-up pose for celebrating.",
    "sad": "(optional) Drooped / head-down pose for disappointment.",
}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default="/dev/ttyACM0")
    ap.add_argument("--id", default="pekingclaw")
    ap.add_argument("--out", default=str(POSES_FILE))
    ap.add_argument("--mock", action="store_true")
    args = ap.parse_args()

    arm = MockArm() if args.mock else LeRobotArm(args.port, args.id, max_relative_target=None)
    arm.connect()
    poses = {}
    try:
        arm.torque(False)
        print("Torque released. Move the arm by hand (use a dummy fist / the player's fist position).\n")
        for name in REQUIRED_POSES + OPTIONAL_POSES:
            optional = name in OPTIONAL_POSES
            ans = input(f"[{name}] {HINTS[name]}\n  Enter = save{', s = skip' if optional else ''}: ").strip().lower()
            if optional and ans == "s":
                continue
            poses[name] = {k: round(v, 2) for k, v in arm.read().items()}
            print(f"  saved {poses[name]}\n")
    finally:
        arm.disconnect()

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(poses, f, indent=2)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()

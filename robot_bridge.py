#!/usr/bin/env python3
"""Drive the PekingClaw display from a rehearsal console or a vision process."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROBOT_DIR = Path(__file__).resolve().parent / "robot"
DEFAULT_URL = "http://127.0.0.1:8767"


def request_json(base_url, route, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = Request(base_url.rstrip("/") + route, data, {"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=3) as response:
            return json.load(response)
    except HTTPError as error:
        detail = json.load(error).get("error", error.reason)
        raise RuntimeError(f"Display rejected the event ({error.code}): {detail}") from error
    except URLError as error:
        raise RuntimeError(f"Cannot reach the display at {base_url}. Start duck_detective.py first.") from error


def read_state(base_url=DEFAULT_URL):
    return request_json(base_url, "/state")


def send_event(state, event, *, base_url=DEFAULT_URL, **fields):
    """Submit an event against the state captured when the observation began."""
    return request_json(base_url, "/event", {
        **fields, "event": event, "round": state["round"], "revision": state["revision"],
    })


def play_reaction(name, port):
    """Replay a bench-tested clip explicitly assigned by the operator."""
    subprocess.run(
        [sys.executable, str(ROBOT_DIR / "motions.py"), "play", name],
        env={**os.environ, "PEKINGCLAW_PORT": port},
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_URL, help="Local display URL.")
    parser.add_argument("--arm-port", help="Enable physical reaction clips on this serial port.")
    parser.add_argument("--celebrate", help="Motion recording name for a correct guess.")
    parser.add_argument("--disappointed", help="Motion recording name for an incorrect guess.")
    args = parser.parse_args()
    clips = {"correct": args.celebrate, "wrong": args.disappointed}
    if bool(args.arm_port) != any(clips.values()):
        parser.error("Use --arm-port together with --celebrate or --disappointed.")
    available = {path.stem for path in (ROBOT_DIR / "motions").glob("*.json")}
    if any(name and name not in available for name in clips.values()):
        parser.error("Choose a recording from robot/motions (available: " + ", ".join(sorted(available)) + ").")

    commands = {
        "duck": ("duck_seen", {}),
        "still": ("finish_shuffle", {}),
        "left": ("picked", {"choice": "left"}),
        "right": ("picked", {"choice": "right"}),
        "found": ("reveal", {"duck_visible": True}),
        "empty": ("reveal", {"duck_visible": False}),
        "reset": ("reset", {}),
    }
    print("Commands: duck, still, left/right (player's view), found/empty, reset, quit.")
    while True:
        try:
            state = read_state(args.url)
            command = input(f"Round {state['round']} · {state['phase']} > ").strip().lower()
            if command in {"quit", "q"}:
                return
            if command not in commands:
                print("Unknown command.")
                continue
            event, fields = commands[command]
            state = send_event(state, event, base_url=args.url, **fields)
            clip = clips.get(state["outcome"]) if event == "reveal" else None
            if clip:
                play_reaction(clip, args.arm_port)
        except (EOFError, KeyboardInterrupt):
            print()
            return
        except subprocess.CalledProcessError as error:
            print(f"Reaction playback failed (exit {error.returncode}).", file=sys.stderr)
        except RuntimeError as error:
            print(error, file=sys.stderr)
            if isinstance(error.__cause__, URLError) and not isinstance(error.__cause__, HTTPError):
                return 1


if __name__ == "__main__":
    sys.exit(main())

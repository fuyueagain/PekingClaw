"""Chat window server: a normal-looking chat with the robot that secretly drives the arm.

Run:  python -m pekingclaw.server            (real arm)
      python -m pekingclaw.server --mock     (no hardware)
Then open http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import json
import logging
import random
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .arm import POSES_FILE, Controller, LeRobotArm, MockArm, load_poses
from .codebook import AMBIGUOUS, CELEBRATE, LEFT, NONE, RIGHT, SAD, Codebook

log = logging.getLogger("pekingclaw.server")
STATIC = Path(__file__).resolve().parent / "static"

# The same reply pool is used for BOTH directions so onlookers learn nothing.
REPLIES = {
    "guess": [
        "Hmm... let me think 🤔", "I was watching very closely! 👀", "I think I know where the duck is 🦆",
        "Okay okay, I've got a feeling about this one...", "My sensors are tingling! 🤖", "Quack-ulating... 🧮🦆",
        "Don't move your hands! Here I come...", "I never take my eyes off the duck 😎",
    ],
    "celebrate": ["Yay! I knew it! 🎉", "Woohoo! Robot 1, Human 0! 🏆", "Quack quack hooray! 🦆🎊", "Too easy! 😎✨"],
    "sad": ["Aww... you tricked me 🥺", "Nooo! I was so sure... 😢", "Next time I'll get it! 💪🥲", "Quack... 😞"],
    "busy": ["Wait, wait, I'm still moving! 🤖", "One thing at a time! 😅"],
    "chat": [
        "Quack? 🦆 Show me the duck, then hide it in one hand!", "I'm ready to play! Show me the little duck 🦆",
        "Shuffle your hands as much as you like, I'm watching 👀", "Hi! I'm PekingClaw, the duck detective 🕵️🦆",
        "Hide the duck and make two fists when you're done ✊✊",
    ],
}

SLASH = {"/left": LEFT, "/right": RIGHT, "/celebrate": CELEBRATE, "/sad": SAD,
         "/think": "think", "/home": "home", "/torque_off": "torque_off"}


class App:
    def __init__(self, controller: Controller, codebook: Codebook):
        self.ctl, self.cb = controller, codebook

    def handle(self, text: str) -> dict:
        text = (text or "").strip()
        cmd = text.split()[0].lower() if text.startswith("/") else None
        if cmd == "/stop":
            self.ctl.emergency_stop()
            return {"reply": "🛑 Stopped (torque off).", "t": 0}
        if cmd in SLASH:
            action, intent_kind = SLASH[cmd], SLASH[cmd]
        elif cmd:
            return {"reply": "Commands: " + " ".join(list(SLASH) + ["/stop"]), "t": 0}
        else:
            intent = self.cb.classify(text)
            intent_kind = action = intent.kind
            log.info("msg=%r -> %s %s", text, intent.kind, intent.matches)

        if action in (NONE,):
            return {"reply": random.choice(REPLIES["chat"]), "t": 0}
        if action == AMBIGUOUS:
            return {"reply": random.choice(REPLIES["guess"]), "t": 3}  # tiny centre dot = not understood

        if not self.ctl.submit(action):
            return {"reply": random.choice(REPLIES["busy"]), "t": 0}

        pool = {"left": "guess", "right": "guess", "celebrate": "celebrate", "sad": "sad"}.get(intent_kind, "guess")
        t = {LEFT: 1, RIGHT: 2}.get(intent_kind, 4)  # covert ack for the operator
        return {"reply": random.choice(REPLIES[pool]), "t": t}


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):  # quiet
            log.debug(fmt, *a)

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path != "/api/chat":
                return self._send(404, b"not found", "text/plain")
            n = int(self.headers.get("Content-Length", 0))
            try:
                text = json.loads(self.rfile.read(n) or b"{}").get("text", "")
            except json.JSONDecodeError:
                return self._send(400, b"bad json", "text/plain")
            out = app.handle(text)
            self._send(200, json.dumps(out).encode(), "application/json")

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="/dev/ttyACM0", help="serial port of the follower arm")
    ap.add_argument("--id", default="pekingclaw", help="LeRobot robot id (calibration name)")
    ap.add_argument("--poses", default=str(POSES_FILE))
    ap.add_argument("--codebook", default=None, help="defaults to config/codebook.local.json")
    ap.add_argument("--mock", action="store_true", help="run without hardware")
    ap.add_argument("--speed", type=float, default=1.0, help="motion speed multiplier (<1 = slower)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--http-port", type=int, default=8000)
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    codebook, cb_path = Codebook.load(args.codebook)
    log.info("codebook: %s", cb_path)

    if args.mock and not Path(args.poses).exists():
        poses = json.loads((Path(__file__).resolve().parent.parent / "config" / "poses.example.json").read_text())
    else:
        poses = load_poses(Path(args.poses))

    arm = MockArm() if args.mock else LeRobotArm(args.port, args.id)
    arm.connect()
    ctl = Controller(arm, poses, speed=args.speed)
    ctl.submit("home")

    server = ThreadingHTTPServer((args.host, args.http_port), make_handler(App(ctl, codebook)))
    log.info("chat window: http://%s:%d", args.host, args.http_port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        arm.disconnect()


if __name__ == "__main__":
    main()

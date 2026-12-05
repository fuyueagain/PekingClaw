#!/usr/bin/env python3
"""PekingClaw. Run this file with Python 3.10+ and open the printed URL.

Robot integration (--live): GET /state returns the current state. POST /event
with JSON containing event, round and revision from that state. Send events in
this order:
  duck_seen -> finish_shuffle -> picked -> reveal
  picked also takes choice="left" or "right" (player's own hand).
  reveal also takes duck_visible=true/false for the SELECTED hand only.
Send finish_shuffle after both fists are closed and motion has settled.
Publish picked after the robot has indicated its choice. Publish reveal after
the selected fist opens. The returned phase and outcome can cue a robot
expression. POST reset starts a new round. No motion is performed by this app.
"""

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


TRANSITIONS = {
    ("ready", "duck_seen"): "shuffle",
    ("shuffle", "finish_shuffle"): "picking",
    ("picking", "picked"): "reveal",
    ("reveal", "reveal"): "result",
}


class Game:
    def __init__(self, demo):
        self.demo = demo
        self.lock = threading.Lock()
        self.state = {
            "round": 1, "revision": 0, "phase": "ready",
            "choice": None, "outcome": None, "demo": demo,
        }

    def snapshot(self):
        with self.lock:
            return self.state.copy()

    def apply(self, data):
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        event = data.get("event")
        if not isinstance(event, str):
            raise ValueError("An event name is required.")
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
                if event == "reveal":
                    visible = data.get("duck_visible")
                    if not isinstance(visible, bool):
                        raise ValueError("duck_visible must be a boolean.")
                    state["outcome"] = "correct" if visible else "wrong"
                state["phase"] = next_phase
            state["revision"] += 1
            return state.copy()


class Conflict(ValueError):
    pass


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PekingClaw</title>
<style>
:root{color-scheme:light;--ink:#172a24;--paper:#f7f5e9;--line:#dedfd1;--green:#1c3730;--accent:#e5eb7f;--muted:#53665d}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:500 16px/1.4 system-ui,-apple-system,sans-serif}
button{font:inherit;cursor:pointer}button:focus-visible{outline:3px solid #a66523;outline-offset:4px}[hidden]{display:none!important}
.app{max-width:1440px;margin:auto;padding:24px clamp(16px,4vw,60px)}
header{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:19px}
.brand{display:flex;align-items:center;gap:10px;font-weight:850;letter-spacing:-.045em;font-size:22px}
.logo{display:grid;place-items:center;width:38px;height:38px;background:#f0d879;border:1px solid #d6b95e;border-radius:11px;font-size:22px}
.tools{display:flex;align-items:center;gap:8px}
.button{background:#fffdf3;color:var(--ink);border:1px solid #bfc6b8;border-radius:10px;padding:8px 13px;font-weight:700;white-space:nowrap}
.button:hover{background:#eaf0dc}.button[aria-pressed=true]{background:#e5edc8}
.stage{--field:#d9e6ba;--face:#f5e189;position:relative;min-height:clamp(460px,70vh,760px);isolation:isolate;overflow:hidden;border-radius:30px;border:1px solid var(--green);background:var(--green);color:#fffdf0;display:grid;grid-template-columns:1.08fr .92fr;align-items:center;gap:10px;padding:clamp(26px,4vh,58px) clamp(28px,5vw,76px)}
.stage:before{position:absolute;inset:0;z-index:-1;content:"";background-image:radial-gradient(#c6e5ae 1px,transparent 1px);background-size:23px 23px;opacity:.14}
.stage[data-phase=shuffle]{--field:#e4de9a}.stage[data-phase=picking]{--field:#c4d7ec}.stage[data-phase=reveal]{--field:#e8ceaa}
.stage[data-phase=correct]{--field:#e5ed98;--face:#ffdf75}.stage[data-phase=wrong]{--field:#c5cee7;--face:#dae0f4}
.copy{position:relative;z-index:2;max-width:660px}
.label{display:inline-flex;align-items:center;gap:9px;color:#e4eccb;border:1px solid #6e8e78;border-radius:100px;padding:7px 12px;text-transform:uppercase;letter-spacing:.12em;font-size:12px;font-weight:800}
.label:before{content:"";background:var(--field);width:7px;height:7px;border-radius:50%}
h1{font-size:clamp(52px,7.1vw,105px);font-weight:850;line-height:.96;letter-spacing:-.065em;word-spacing:.035em;text-wrap:balance;margin:22px 0}
p{margin:0}.hint{color:#e0ecd8;max-width:31ch;font-size:clamp(17px,2vw,25px);line-height:1.35}
.scene{position:relative;display:grid;place-items:center;aspect-ratio:1;width:100%;max-width:min(540px,58vh);justify-self:center}
.orbit{position:absolute;inset:5%;background:var(--field);border-radius:50%;border:1px solid #d1ddba;transition:background .45s;box-shadow:0 0 0 12px #eef6ca1c,0 0 0 24px #eef6ca0e}
.orbit:after{content:"";position:absolute;inset:7%;border:1px dashed #23403357;border-radius:50%}
.bot{position:absolute;inset:25% 17% 27%;background:var(--face);border:clamp(4px,.6vw,8px) solid #192d26;border-radius:29% 29% 34% 34%;box-shadow:0 13px 0 #192d26,0 22px 24px #283c3255;transform-origin:50% 85%;animation:hover 4s ease-in-out infinite;transition:background .45s}
.antenna{position:absolute;left:47%;top:-24%;width:6%;height:22%;background:#192d26;border-radius:10px}
.antenna:before{content:"";position:absolute;left:50%;top:-14%;width:230%;aspect-ratio:1;background:#f7ca60;border:3px solid #192d26;border-radius:50%;transform:translate(-50%,-15%)}
.eye{position:absolute;top:30%;width:17%;height:25%;border-radius:50%;background:#1c322a;animation:blink 5s infinite}
.eye.left{left:21%}.eye.right{right:21%}
.eye:before{content:"";position:absolute;top:14%;left:23%;width:28%;aspect-ratio:1;border-radius:50%;background:#fff8de}
.cheek{position:absolute;top:59%;width:13%;height:8%;background:#ed9c76;border-radius:50%;opacity:.9}
.cheek.left{left:12%}.cheek.right{right:12%}
.mouth{position:absolute;left:39%;top:61%;width:22%;height:17%;border:4px solid #1c322a;border-top:0;border-radius:0 0 70px 70px}
.stage[data-phase=shuffle] .eye{transform:translateX(20%)}.stage[data-phase=picking] .eye.right{height:13%;top:37%}
.stage[data-phase=reveal] .mouth{width:12%;left:44%;height:19%;border:4px solid #1c322a;border-radius:50%}
.stage[data-phase=correct] .bot{animation:laugh .52s ease-in-out infinite alternate}
.stage[data-phase=correct] .eye{height:13%;border:4px solid #1c322a;border-bottom:0;border-radius:65% 65% 0 0;background:transparent;animation:none}
.stage[data-phase=correct] .eye:before{display:none}.stage[data-phase=correct] .mouth{background:#1c322a;height:23%;width:30%;left:35%;overflow:hidden}
.stage[data-phase=correct] .mouth:after{content:"";position:absolute;inset:53% 17% -30%;background:#f3917b;border-radius:50%}
.stage[data-phase=wrong] .bot{animation:slump .65s cubic-bezier(.12,.84,.3,1) both}
.stage[data-phase=wrong] .eye{transform:translateY(12%);height:20%}
.stage[data-phase=wrong] .mouth{border:4px solid #1c322a;border-bottom:0;border-radius:70px 70px 0 0;height:12%}
.spark{position:absolute;color:#22392f;font-size:clamp(19px,4vw,48px);font-weight:950;line-height:1}
.spark.one{left:12%;top:23%}.spark.two{right:12%;top:17%}.spark.three{right:8%;bottom:22%;font-size:26px}
.stage[data-phase=correct] .spark{animation:spark .65s infinite alternate}.stage[data-phase=wrong] .spark{opacity:.25}
@keyframes hover{50%{transform:translateY(-4%)}}@keyframes blink{0%,44%,48%,100%{scale:1 1}46%{scale:1 .12}}
@keyframes laugh{from{transform:rotate(-6deg)}to{transform:rotate(6deg) translateY(-11%)}}
@keyframes slump{to{transform:translateY(20%) rotate(-15deg)}}@keyframes spark{to{transform:scale(1.4) rotate(20deg)}}
.progress{display:flex;flex-wrap:wrap;gap:7px;margin:13px 0}.step{padding:4px 10px;border-radius:100px;border:1px solid var(--line);color:var(--muted);font-size:13px}.step[aria-current=step]{background:#e2ebbb;color:var(--ink);border-color:#aab88a;font-weight:800}
footer{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;border-top:1px solid var(--line);padding-top:13px}
.controls{display:flex;flex-wrap:wrap;gap:8px}.meta{display:flex;align-items:center;gap:10px;color:var(--muted);font-size:13px}.meta strong{color:var(--ink)}
#notice{color:#9a462e;font-size:13px;margin-top:8px}
@media(max-width:750px){.stage{grid-template-columns:1fr;gap:0;padding:25px;min-height:0}.scene{width:min(75vw,320px);max-width:none;grid-row:1;margin:0 auto 14px}.copy{padding-bottom:8px}h1{font-size:clamp(47px,11vw,68px);margin:14px 0}.hint{font-size:19px}.brand{font-size:18px}.button{padding:7px 9px}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation:none!important;transition:none!important}.stage[data-phase=wrong] .bot{transform:translateY(20%) rotate(-15deg)}}
</style>
</head>
<body>
<main class="app">
<header>
  <div class="brand"><span class="logo" aria-hidden="true">🦆</span> PekingClaw</div>
  <div class="tools">
    <button type="button" class="button" id="audio" aria-pressed="false">Enable sound</button>
    <button type="button" class="button" id="full">Full screen</button>
  </div>
</header>
<section class="stage" id="stage" data-phase="ready">
  <div class="copy" aria-live="polite"><span class="label" id="label">Ready</span><h1 id="title">Show me the duck.</h1><p class="hint" id="hint">Hold it up so I can see it.</p></div>
  <div class="scene" aria-hidden="true">
    <div class="orbit"></div><span class="spark one">✦</span><span class="spark two">✧</span><span class="spark three">✦</span>
    <div class="bot"><i class="antenna"></i><i class="eye left"></i><i class="eye right"></i><i class="cheek left"></i><i class="cheek right"></i><i class="mouth"></i></div>
  </div>
</section>
<nav class="progress" aria-label="Round progress">
  <span class="step" data-step="ready">Show</span><span class="step" data-step="shuffle">Shuffle</span>
  <span class="step" data-step="picking">Pick</span><span class="step" data-step="reveal">Reveal</span><span class="step" data-step="result">Result</span>
</nav>
<footer>
  <div class="meta"><strong id="mode">Connecting…</strong><span id="round"></span></div>
  <div class="controls" id="controls"></div>
</footer>
<p id="notice" aria-live="polite"></p>
</main>
<script>
const byId = id => document.getElementById(id);
const phases = {
  ready: ['Ready', 'Show me the duck.', 'Hold it up so I can see it.'],
  shuffle: ['Tracking', 'Shuffle your fists.', 'Hide the duck, move your fists around, then hold both closed fists still.'],
  picking: ['Choosing', 'Let me pick one…', 'Keep both fists still while I choose.'],
  reveal: ['Reveal', 'Open that fist!', 'Show me what’s inside the hand I picked.'],
  correct: ['I guessed right', 'Ha! I found it!', 'The duck detective strikes again.'],
  wrong: ['You fooled me', 'Oh, quack.', 'You got me this time.']
};
const demo = {
  ready: [['1', 'Duck detected', 'duck_seen']],
  shuffle: [['2', 'Fists still', 'finish_shuffle']],
  picking: [['ArrowLeft', 'Pick left', 'picked', {choice: 'left'}],
            ['ArrowRight', 'Pick right', 'picked', {choice: 'right'}]],
  reveal: [['w', 'Duck inside', 'reveal', {duck_visible: true}],
           ['x', 'Empty fist', 'reveal', {duck_visible: false}]],
  result: []
};
let state, busy = false, enabled = false, audio, cueId = 0;

function play(id, message) {
  if (!enabled) return;
  const currentCue = ++cueId;
  const melodies = {
    ready: [392, 523], shuffle: [440, 587], picking: [392, 440, 494],
    reveal: [523, 659], correct: [523, 659, 784, 1047], wrong: [523, 440, 330, 262]
  };
  if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  const notes = melodies[id];
  if (audio && audio.state === 'running') {
    notes.forEach((hz, index) => {
      const start = audio.currentTime + index * .105;
      const oscillator = audio.createOscillator();
      const volume = audio.createGain();
      oscillator.type = 'triangle';
      oscillator.frequency.value = hz;
      volume.gain.setValueAtTime(.001, start);
      volume.gain.exponentialRampToValueAtTime(.12, start + .025);
      volume.gain.exponentialRampToValueAtTime(.001, start + .15);
      oscillator.connect(volume).connect(audio.destination);
      oscillator.start(start);
      oscillator.stop(start + .16);
    });
  }
  if ('speechSynthesis' in window && 'SpeechSynthesisUtterance' in window) setTimeout(() => {
    if (enabled && currentCue === cueId) {
      const voice = new SpeechSynthesisUtterance(message);
      voice.lang = 'en-US';
      voice.rate = .95;
      voice.pitch = id === 'correct' ? 1.25 : id === 'wrong' ? .78 : 1.05;
      window.speechSynthesis.speak(voice);
    }
  }, notes.length * 105 + 50);
}

function cue(state) {
  const phase = state.outcome || state.phase;
  const [label, title, hint] = phases[phase];
  const detail = state.phase === 'reveal' ? 'Open the ' + state.choice + ' fist.' : hint;
  return {phase, label, title, detail};
}

function actions() {
  if (!state) return [];
  return [...(state.demo ? demo[state.phase] : []), ['r', state.phase === 'result' ? 'Play again' : 'Reset round', 'reset']];
}

function render(next) {
  if (state && next.revision <= state.revision) return;
  state = next;
  const {phase, label, title, detail} = cue(state);
  byId('stage').dataset.phase = phase;
  byId('label').textContent = label;
  byId('title').textContent = title;
  byId('hint').textContent = detail;
  byId('mode').textContent = state.demo ? 'Demo controls' : 'Robot integration';
  byId('round').textContent = 'Round ' + state.round;
  for (const step of document.querySelectorAll('[data-step]')) {
    if (step.dataset.step === state.phase) step.setAttribute('aria-current', 'step');
    else step.removeAttribute('aria-current');
  }
  byId('controls').replaceChildren(...actions().map(action => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'button';
    button.textContent = action[1];
    button.addEventListener('click', () => send(action));
    return button;
  }));
  play(phase, state.phase === 'reveal' ? detail : title);
}

async function send(action) {
  if (busy || !state) return;
  busy = true;
  try {
    const response = await fetch('/event', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({event: action[2], round: state.round, revision: state.revision, ...action[3]})
    });
    const reply = await response.json();
    if (!response.ok) throw Error(reply.error);
    render(reply);
    byId('notice').textContent = '';
  } catch (error) {
    byId('notice').textContent = error.message;
  } finally {
    busy = false;
  }
}

async function poll() {
  try {
    const response = await fetch('/state', {cache: 'no-store'});
    if (!response.ok) throw Error('Cannot reach the game server.');
    if (byId('notice').dataset.offline) {
      byId('notice').textContent = '';
      delete byId('notice').dataset.offline;
    }
    render(await response.json());
  } catch (error) {
    byId('notice').dataset.offline = 'true';
    byId('notice').textContent = 'Game server disconnected. Reconnecting…';
  }
  setTimeout(poll, 250);
}

byId('audio').addEventListener('click', async () => {
  enabled = !enabled;
  byId('audio').setAttribute('aria-pressed', enabled);
  byId('audio').textContent = enabled ? 'Sound on' : 'Enable sound';
  if (enabled) {
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (Audio) {
      try {
        audio ||= new Audio();
        await audio.resume();
      } catch {}
    }
    if (state) {
      const {phase, title, detail} = cue(state);
      play(phase, state.phase === 'reveal' ? detail : title);
    }
  } else if ('speechSynthesis' in window) window.speechSynthesis.cancel();
});
if (!document.fullscreenEnabled) byId('full').hidden = true;
byId('full').addEventListener('click', async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch {}
});
document.addEventListener('fullscreenchange', () => {
  byId('full').textContent = document.fullscreenElement ? 'Exit full screen' : 'Full screen';
});
document.addEventListener('keydown', event => {
  if (!state?.demo || event.repeat || event.altKey || event.ctrlKey || event.metaKey) return;
  const action = actions().find(action => action[0].toLowerCase() === event.key.toLowerCase());
  if (action) {
    event.preventDefault();
    send(action);
  }
});
poll();
</script>
</body></html>"""


def make_handler(game):
    class Handler(BaseHTTPRequestHandler):
        def response(self, code, value, content_type="application/json"):
            body = (json.dumps(value) if content_type == "application/json" else value).encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def allowed_host(self):
            port = self.server.server_port
            return self.headers.get("Host") in (f"localhost:{port}", f"127.0.0.1:{port}")

        def do_GET(self):
            if not self.allowed_host():
                self.response(403, {"error": "Use the printed local URL."})
            elif self.path == "/":
                self.response(200, PAGE, "text/html")
            elif self.path == "/state":
                self.response(200, game.snapshot())
            else:
                self.response(404, {"error": "Unknown route."})

        def do_POST(self):
            if not self.allowed_host():
                self.response(403, {"error": "Use the printed local URL."})
                return
            origin = self.headers.get("Origin")
            if origin is not None and origin != f"http://{self.headers['Host']}":
                self.response(403, {"error": "External browser origins cannot send events."})
                return
            if self.path != "/event":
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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8767, help="Local browser port (default 8767).")
    parser.add_argument("--live", action="store_true", help="Wait for events from an external robot process.")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(Game(demo=not args.live))) as server:
        print(f"PekingClaw · http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

# PekingClaw 🦆🤖

**Guess which hand holds the duck!** An interactive human-robot guessing game built on the **SO-ARM101** robotic arm, combining visual tracking, physical interaction, and emotional expression.

## How It Works

1. **Present** – The player shows a small duck figure to the robot.
2. **Hide** – The player hides the duck in one hand.
3. **Shuffle** – The player moves their hands around, possibly transferring the duck between them, while the robot visually tracks every move.
4. **Fists** – The player presents both closed fists.
5. **Guess** – The robot decides whether the duck is in the player's **left or right hand** and gently taps the selected fist.
6. **Reveal** – The player opens their hand to show the answer.
7. **React** – The robot celebrates a correct guess or shows disappointment at a wrong one.

> "Left" and "right" always refer to the **player's own** hands, not positions in the camera image.

The goal is a playful, engaging interaction that gives the robot a sense of personality through **perception, decision-making, and expressive behaviour**.

## Hardware

- SO-ARM101 follower arm (leader arm optional, for recording expressive motions)
- Fixed camera covering the player's hand area (wrist camera optional)
- Compute host (PC with GPU or Jetson)
- Display + speaker for the robot's face and sound effects
- A small, brightly coloured duck figure
- Soft tapping tip and a physical emergency stop

## Run the game display

With Python 3.10 or newer, run:

```bash
python3 duck_detective.py
```

Open the printed URL and select **Enable sound**. The demo controls play a complete round with no robot attached.

## Rehearse with the robot controller

Run the display with `python3 duck_detective.py --live`, then run `python3 robot_bridge.py` in a second terminal on the same machine. The bridge accepts `duck`, `still`, `left` or `right`, `found` or `empty`, and `reset`. Use the player's perspective for left and right. Issue the side command once the choice has been indicated and the arm is clear of the fist.

The console can replay a recorded reaction after a reveal when given an explicit arm port and a recording assigned to that outcome. Install the serial dependency with `python -m pip install -r robot/requirements.txt`, then see `python robot_bridge.py --help` for the reaction flags. The supplied recordings `a` and `b` have no assigned role. Review and bench-test a clip away from players before mapping it to an outcome.

The original SO-ARM101 scripts and pose recordings are under [robot](robot/). They use a direct Feetech USB serial driver. Some scripts open the port and move the arm as soon as they start. Run only one arm controller at a time.

## Connect vision or Dream Labs

Use `robot_bridge.read_state()` and `robot_bridge.send_event(state, event, **fields)` from the vision/controller process. Capture the state before starting an observation or movement. The round and revision reject events that arrive after a reset or another transition.

| Event | When to publish | Extra fields |
| --- | --- | --- |
| `duck_seen` | The duck has been confirmed in view | |
| `finish_shuffle` | Both fists are closed and motion has settled | |
| `picked` | Choice indicated and arm clear of the selected fist | `choice` is `left` or `right` from the player's perspective |
| `reveal` | The selected fist has opened | `duck_visible` is true if the selected fist contains the duck |
| `reset` | Start a new round | |

The display and manual rehearsal are implemented. Automated camera detection, Dream Labs policy inference, and the calibrated tap are pending.

## Documentation

- [Product Requirements Document (PRD)](docs/PRD.md) – game flow, functional requirements, emotion design, safety, milestones, and open questions
- [Chat Window Control](docs/CHAT_CONTROL.md) – control the arm from a chat window with secret code phrases

## Project Status

🚧 Prototype – camera and tapping integration in progress (see [Open Questions](docs/PRD.md#12-open-questions)).

## Safety

The arm makes physical contact with players. Tapping uses limited speed and torque with a soft tip, the workspace is restricted away from the player's face, and an emergency stop must always be within reach. Children should play under supervision.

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

## Software Stack (planned)

- Python
- [LeRobot](https://github.com/huggingface/lerobot) – arm control, motion recording & replay
- OpenCV + MediaPipe Hands – hand tracking, handedness, and fist/open detection
- Ultralytics YOLO / colour segmentation – duck detection
- Simple web UI – robot face and operator panel

## Documentation

- [Product Requirements Document (PRD)](docs/PRD.md) – game flow, functional requirements, emotion design, safety, milestones, and open questions

## Project Status

🚧 Early stage – requirements are being finalised (see [Open Questions](docs/PRD.md#12-open-questions)).

## Safety

The arm makes physical contact with players. Tapping uses limited speed and torque with a soft tip, the workspace is restricted away from the player's face, and an emergency stop must always be within reach. Children should play under supervision.

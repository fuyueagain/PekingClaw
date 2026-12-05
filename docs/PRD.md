# PekingDuck 🦆 — Guess Which Hand Holds the Duck · Product Requirements Document (PRD)

| Item | Details |
|---|---|
| Version | v0.1 (Draft) |
| Date | 2026-12-05 |
| Hardware platform | SO-ARM101 robotic arm (LeRobot ecosystem, STS3215 servos) |
| Status | Pending confirmation (see Section 12, "Open Questions") |

---

## 1. Overview

PekingDuck is an **interactive human-robot guessing game** that combines visual tracking, physical interaction, and emotional expression.

1. The player presents a small duck figure to the robotic arm.
2. The player hides the duck in one hand, then moves their hands around, **possibly transferring the duck between hands**.
3. The robot visually tracks the hand movements throughout.
4. The player presents **both closed fists** to the robot.
5. The robot decides whether the duck is in the **left or right hand** and indicates its choice by **gently tapping** the selected fist.
6. The player opens their hand to reveal the answer.
7. The robot reacts emotionally: it **celebrates** a correct guess and shows **disappointment** after a wrong one.

**Goal**: Create a playful, engaging human-robot interaction that gives the robot a sense of personality through perception, decision-making, and expressive behaviour.

---

## 2. Goals and Non-Goals

### 2.1 Goals
- G1: Run a complete, smooth round (present → hide → shuffle → fists → point → reveal → react) in ≤ 60 seconds.
- G2: The arm reliably and safely **indicates the player's left or right hand** (from the player's own perspective).
- G3: Under standard play, the guess accuracy is clearly above 50% (targets in Section 9).
- G4: Emotional reactions are easily recognisable — passers-by can tell "happy" from "sad" at a glance.
- G5: Able to run continuously at an exhibition/open day unattended (or with minimal supervision).

### 2.2 Non-Goals (out of scope for v1)
- No spoken dialogue (simple sound effects / TTS announcements are optional).
- No multiplayer; only one player's pair of hands is tracked at a time.
- No guarantee of detecting "magician-level" sleight of hand (very fast transfers, concealment techniques).
- The arm does not grasp the duck.

---

## 3. Users and Scenarios

| Role | Description |
|---|---|
| Visitor / Player | Members of the public, including children; **must be able to play without instructions**; plays with left and right hands |
| Operator | Powers on, calibrates, handles exceptions, resets |
| Developer | Tunes parameters, collects data, trains/debugs models |

**Typical scenario**: An exhibition or lab open-day booth. The arm and camera are fixed on a table; the player sits/stands at the table directly facing the arm.

---

## 4. Key Definition: Left Hand / Right Hand

> ⚠️ This is the most error-prone part of the project and must be defined consistently.

- **"Left hand / right hand" always refers to the player's own left / right hand.**
- The arm and camera **face** the player, therefore (with a non-mirrored image):
  - The player's **left hand** appears on the **right side** of the camera image;
  - The player's **right hand** appears on the **left side** of the camera image.
- Implementation: use the handedness label from a hand-landmark model (e.g. MediaPipe Hands), cross-checked with the horizontal position in the image. Note that MediaPipe assumes a mirrored selfie image by default — flip according to the actual camera setup.
- When pointing, in addition to the physical tap, the robot should **announce "Your left hand!" / "Your right hand!" on screen and/or via audio** to avoid ambiguity.
- If the player crosses their arms when presenting fists (left hand on the right side), the **true identity** of the hand (left/right) takes precedence over position. Whether crossed fists are supported: see Open Question Q5.

---

## 5. Game Flow

### 5.1 Main Flow

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> PRESENT_DUCK: Player's hands detected
    PRESENT_DUCK --> HIDING: Duck recognised and confirmed
    HIDING --> SHUFFLING: Duck enclosed in a hand (disappears)
    SHUFFLING --> FISTS_READY: Both fists held still for >= 1s
    FISTS_READY --> DECIDE
    DECIDE --> POINT_TAP: Output left/right + confidence
    POINT_TAP --> AWAIT_REVEAL: Tap complete, arm back at safe pose
    AWAIT_REVEAL --> REACT: Duck detected (or not) in opened hand
    REACT --> RESET: Celebration / disappointment finished
    RESET --> IDLE
    PRESENT_DUCK --> IDLE: Timeout
    SHUFFLING --> IDLE: Hands out of view timeout
    AWAIT_REVEAL --> REACT: Timeout / manual operator judgement
```

### 5.2 Stage Details

| Stage | Player action | Robot behaviour | Exit condition |
|---|---|---|---|
| IDLE | None | Gentle "breathing" sway, "looking around" to attract visitors; screen prompt "Show me the little duck!" | Hands enter the play area |
| PRESENT_DUCK | Shows the duck on an open palm | Arm "leans in to look", nods to say "I see it" | Duck stably detected for ≥ 0.5s |
| HIDING | Closes fist, hiding the duck in one hand | Records the hand where the duck was last visible → initial belief | Duck not visible and both hands are fists |
| SHUFFLING | Moves hands, possibly transferring | Arm/camera follows the hands ("watching closely"); belief updated continuously in the background | Both fists held out still for ≥ 1s |
| DECIDE | Waits | "Thinking" motion (head tilt, looking back and forth between fists), 0.5–2s | Decision produced |
| POINT_TAP | Keeps fists still | Moves slowly above the selected fist → taps once → retracts; announces "Left hand!" / "Right hand!" | Tap complete |
| AWAIT_REVEAL | Opens both hands (or the selected one) | Arm "holds its breath" | Duck location detected, or 10s timeout |
| REACT | Watches | Correct → celebrate; wrong → disappointed (see Section 7) | Animation finished |
| RESET | May play again | Returns to idle pose | — |

---

## 6. Functional Requirements

### 6.1 Visual Perception (P0)
- F1 **Duck detection**: Detect the duck in the image (colour segmentation and/or a lightweight detector such as a fine-tuned YOLO), outputting position and confidence.
- F2 **Hand detection and landmarks**: Detect 21 landmarks per hand, handedness (left/right), and hand state (open/fist).
- F3 **Duck–hand association**: Determine which hand the duck is currently in or near.
- F4 **Continuous two-hand tracking**: Maintain left/right hand identities through fast motion, brief crossing, and partial occlusion.
- F5 **Transfer event detection**: Identify moments when a transfer may occur (hands approaching/touching), plus cues such as hand shape and speed changes before and after.
- F6 **Fists-ready detection**: Both fists inside the designated area and still for ≥ 1s.
- F7 **Reveal detection**: After the player opens their hand(s), determine which hand shows the duck → automatically judge win/loss.

### 6.2 Decision Making (P0)
- F8 **Belief tracking**: Maintain `P(duck in left hand)`, initialised in the HIDING stage and updated at each potential transfer event based on observed cues.
  - v1: Rule-based (last visible position + transfer event count + cue scoring).
  - v2 (optional): Train a temporal classifier on recorded real game sessions (input: two-hand landmark sequences → output: left/right).
- F9 **Personality-driven decisions** (optional): At low confidence, the robot can show "hesitation" (looking back and forth, pretending to tap one hand then changing its mind) for added drama.

### 6.3 Arm Motion (P0)
- F10 **Visual following**: During shuffling, the end effector/"head" orientation follows the centre of the hands (creating the feeling of "it's watching me").
- F11 **Pointing tap**: Convert the fist position from camera coordinates to arm coordinates via hand-eye calibration, plan a path above the fist, and tap gently.
- F12 **Expressive motion library**: Pre-recorded / keyframed motion sequences (nod, shake head, tilt head, dance, droop, etc.).
- F13 **Safe reset**: Return to a safe pose and release torque at any time with one action.

### 6.4 Expression and Feedback (P1)
- F14 Screen display: game prompts, the robot's "face", the chosen hand ("Left hand / Right hand"), round result, and cumulative score.
- F15 Sound effects / TTS: seeing the duck, thinking, "I think it's your left hand!", cheering, sighing, etc.
- F16 (Optional) LED lighting effects matching emotions.

### 6.5 Operations (P1)
- F17 Operator panel: start/stop, manual win/loss judgement, emergency stop, camera feed with detection overlay, logs.
- F18 Data logging: save per-round video clips, landmark sequences, decisions, and results (for training and statistics), subject to privacy requirements (see Q12).

---

## 7. Emotional Expression Design

| Emotion | Trigger | Arm motion | Sound / Screen |
|---|---|---|---|
| Curious | Sees the duck | Leans forward, tilts head, small nods | "Wow, a little duck!" |
| Focused | During shuffling | Watches the hands intently, small following motions | Screen: eyes follow the hands |
| Thinking | Deciding | "Looks" back and forth between fists, gripper opens/closes slightly | "Hmm…" |
| Confident | High-confidence choice | Direct, crisp tap | "This one!" |
| Hesitant | Low-confidence choice | Reaches toward one fist, pauses, switches to the other | "Uh… this one?" |
| Celebrating | Correct guess | Raises up, sways side to side "dancing", rapid gripper open/close "clapping" | Cheering, confetti on screen |
| Disappointed | Wrong guess | Slowly droops, gently shakes head, "sighing" sink | "Oh no… let's play again!" |
| Determined | ≥ 2 wrong guesses in a row | After disappointment, "clenches fist" to say "I'll win next time" | "I won't lose next round!" |

Principle: motions should be **exaggerated but slow** — amplitude over speed; all motions stay clear of the player's body.

---

## 8. Hardware and System Architecture

### 8.1 Hardware List (initial)
| Component | Notes |
|---|---|
| SO-ARM101 follower arm | Performs the motions; 6 DOF (including gripper) |
| SO-ARM101 leader arm (optional) | Teleoperation for recording expressive motions |
| Main camera | Fixed top-down/oblique view covering the player's hand area; ≥ 60fps recommended |
| Wrist camera (optional) | Mounted on the end effector for the "lean in to look" effect and close-range calibration |
| Compute host | PC with GPU / Jetson, running perception, decision, and control |
| Display + speaker | Robot face and sound effects |
| Duck figure | High-saturation yellow recommended; small enough to be fully enclosed in a child's fist (~3–4 cm) |
| Tapping tip | **Soft silicone/foam tip** attached to the gripper |
| Emergency stop button | Physical E-stop cutting servo power |

### 8.2 Software Architecture

```mermaid
flowchart LR
    CAM["Camera"] --> PERC["Perception\nDuck detection / Hand landmarks / Tracking"]
    PERC --> BEL["Belief tracking\nP(left hand)"]
    PERC --> FSM["Game state machine"]
    BEL --> FSM
    FSM --> MOT["Motion\nFollowing / Tapping / Expression library"]
    FSM --> UI["Screen + Sound"]
    MOT --> ARM["SO-ARM101\nLeRobot driver"]
    OPS["Operator panel"] --> FSM
    FSM --> LOG["Logging and data recording"]
```

Suggested stack: Python, LeRobot (servo drivers / motion record & replay), OpenCV, MediaPipe Hands, Ultralytics YOLO (duck detection), a simple web UI (robot face + operator panel).

---

## 9. Non-Functional Requirements and Acceptance Metrics

| Category | Metric | Target |
|---|---|---|
| Performance | Perception frame rate | ≥ 30 fps |
| Performance | Fists ready → start pointing latency | ≤ 2 s (including "thinking" performance) |
| Accuracy | Left/right hand identity (static fists) | ≥ 99% |
| Accuracy | Guess accuracy, no-transfer rounds | ≥ 95% |
| Accuracy | Guess accuracy, slow-transfer rounds | ≥ 80% |
| Accuracy | Automatic reveal judgement accuracy | ≥ 95% |
| Motion | Tap position error | ≤ 2 cm (lands on the fist) |
| Safety | Tap contact force | Light touch; limits in Section 10 |
| Experience | Round duration | 30–60 s |
| Stability | Continuous operation | ≥ 4 hours without restart |

> Note: Guess accuracy is a *tunable* experience parameter. Guessing right 100% of the time is boring; if needed, a small amount of deliberate error can be injected to keep the game suspenseful (see Q7).

---

## 10. Safety Requirements (P0)

- S1 Limit servo speed and torque during tapping (STS3215 supports torque limits); the contact tip must be soft.
- S2 Tapping uses "hover above → descend slowly → stop on contact/at target depth → lift immediately"; no sideways swings.
- S3 Physical/software workspace limits; the arm must never enter the player's face height zone.
- S4 Pause motion if a hand moves quickly into the arm's path.
- S5 Physical E-stop + software E-stop; on power loss the arm should release torque gently rather than drop suddenly (consider pose selection).
- S6 Children must be accompanied by an adult or operator; the duck must be large enough to avoid choking hazards.

---

## 11. Milestones (proposed)

| Phase | Scope | Deliverable |
|---|---|---|
| M0 Setup | Arm assembly, calibration, LeRobot running; camera mounted | Teleoperable arm |
| M1 Perception prototype | Duck detection + two-hand landmarks + left/right identification + fist/open recognition | Visualisation demo |
| M2 Motion prototype | Hand-eye calibration, pointing tap, expression library v1 | Arm taps a specified location |
| M3 Game loop | State machine linking the full flow (no-transfer scenario) | Playable demo v1 |
| M4 Transfer recognition | Transfer event detection + belief tracking; game data collection | Accuracy targets met |
| M5 Experience polish | Robot face, sound, hesitation/determination personality; safety testing | Exhibition build |
| M6 Field testing | Real visitor play tests, bug fixes, tuning | Launch |

---

## 12. Open Questions

**Venue and gameplay**
- Q1: What is the venue? (Exhibition / classroom / lab demo) Do players stand or sit? Will there be children?
- Q2: Relative position of arm and player? Face to face across a table (recommended), or side by side?
- Q3: When presenting fists, are they **resting on the table** or **held in the air**? (Affects tap height stability; resting in a marked table area is recommended.)
- Q4: How many transfers are allowed? Is shuffle duration limited (e.g. 5–10 s)? May hands leave the camera view?
- Q5: Are **crossed fists** allowed (left hand on the right side)? If so, the robot still indicates the hand's identity (left/right).

**Judgement and experience**
- Q6: At reveal, does the player open **both hands** or only the selected one? Is win/loss detected automatically, or judged by an operator button?
- Q7: What guess accuracy is desired? "As accurate as possible", or should the robot occasionally guess wrong on purpose for fun?
- Q8: Besides tapping, should the screen/voice announce "left hand / right hand"? Language: Chinese, English, or bilingual?
- Q9: Does the robot need a name / character persona? (Affects expression and dialogue style.)

**Hardware and resources**
- Q10: Is an SO-ARM101 leader arm available? Camera model? Compute platform (PC+GPU / Jetson / Mac)?
- Q11: What does the duck look like (colour, size)? Can we standardise on one model?
- Q12: May we record visitor video for training and statistics? What privacy notice is required?
- Q13: Project deadline, team size, and division of work?

---

## 13. Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Duck fully hidden inside the fist; transfers hard to detect | Low accuracy | Game rules (slow transfers, hands stay in view); use hand-shape/speed cues; collect data to train a temporal model; accept reasonable mistakes and "defuse" them with emotional expression |
| Left/right identity confusion when hands cross | Wrong hand indicated | Double-check with landmark handedness + trajectory continuity; lower confidence during crossings |
| Lighting changes destabilise detection | Recognition failures | Fixed supplementary lighting; high-saturation duck colour; on-site calibration |
| Limited SO-ARM101 positioning accuracy/payload | Missed taps | Restrict the fist area, fists rest on the table; soft tip tolerating ±2 cm error |
| Arm injures a player | Safety incident | All measures in Section 10; on-site supervision |
| Servo overheating during long operation | Downtime | Reduce/release torque while idle; monitor temperature |

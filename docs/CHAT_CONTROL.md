# Chat Window Control

The chat window looks like an ordinary chat with the robot. Behind the scenes, every
message is matched against a **secret codebook** (`config/codebook.local.json`, gitignored)
that tells the SO-ARM101 to tap the player's **left** or **right** fist, celebrate, or look sad.

> "Left" / "right" always mean the **player's own** hands.

## 1. Install

```bash
uv venv --python 3.12 && source .venv/bin/activate
uv pip install "lerobot[feetech]"
```

If the serial port is not accessible: `sudo usermod -aG dialout $USER` (then log out/in).

## 2. Calibrate the arm (once)

```bash
lerobot-find-port                       # find the port, e.g. /dev/ttyACM0
lerobot-calibrate --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=pekingclaw
```

## 3. Record the game poses (once per table setup)

```bash
python -m pekingclaw.record_poses --port /dev/ttyACM0 --id pekingclaw
```

Torque is released; move the arm by hand and press Enter for each pose:
`home`, `left_hover`, `left_tap`, `right_hover`, `right_tap`, and optionally `cheer`, `sad`.
Facing the robot, the player's **left** fist is on the **robot's right** side.
Poses are saved to `config/poses.json` (gitignored).

## 4. Run the chat window

```bash
python -m pekingclaw.server --port /dev/ttyACM0 --id pekingclaw     # real arm
python -m pekingclaw.server --mock                                  # no hardware
```

Open <http://127.0.0.1:8000>. Use `--speed 0.7` for slower motions, `--host 0.0.0.0` to open it from a phone/tablet on the same network.

## 5. How a message is handled

```mermaid
flowchart LR
    A["Chat message"] --> B{"Codebook match"}
    B -->|"left signal"| L["Think, then tap player's LEFT fist"]
    B -->|"right signal"| R["Think, then tap player's RIGHT fist"]
    B -->|"praise"| C["Celebrate"]
    B -->|"commiseration"| S["Disappointed"]
    B -->|"nothing / mixed"| N["Chat reply only, no motion"]
```

- Exact codebook phrases score highest; keywords let you improvise new sentences.
- Mixed left + right signals → no motion (safe default).
- While the arm is moving, new commands are ignored.
- Robot replies come from the **same pool for left and right**, so onlookers learn nothing.
- **Covert ack**: a tiny faint dot flashes at the bottom-left (left understood), bottom-right
  (right understood), or bottom-centre (other action / mixed signal).

## 6. Operator slash commands

| Command | Effect |
|---|---|
| `/left`, `/right` | Tap the player's left / right fist |
| `/celebrate`, `/sad` | Emotional reaction |
| `/think`, `/home` | Thinking motion / go home |
| `/torque_off` | Go home and release torque |
| `/stop` | **Emergency stop**: abort motion and release torque immediately |

## 7. Customising the codebook

Copy `config/codebook.example.json` to `config/codebook.local.json` and edit the phrase and
keyword lists. Run `python -m pytest tests` to make sure no phrase conflicts with another group.
**Never commit the local codebook** — the repository is public.

"""Minimal direct driver for SO-ARM101 (Feetech STS3215 servos).

No lerobot needed - speaks the servo protocol directly over the USB serial link.
Does a small, slow "hello" move: wrist wiggle, then slight base turn, back home.

Usage: python move_arm.py [port]
"""

import math
import sys
import time

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/tty.usbmodem5B790812561"
BAUD = 1_000_000

REG_TORQUE_ENABLE = 40
REG_ACCELERATION = 41
REG_GOAL_POSITION = 42
REG_GOAL_SPEED = 46
REG_PRESENT_POSITION = 56

JOINTS = {
    1: "shoulder_pan",
    2: "shoulder_lift",
    3: "elbow_flex",
    4: "wrist_flex",
    5: "wrist_roll",
    6: "gripper",
}

# STS3215: 0..4095 counts over 360 degrees -> ~11.4 counts per degree
COUNTS_PER_DEG = 4096 / 360


def checksum(body: list[int]) -> int:
    return (~sum(body)) & 0xFF


class Bus:
    def __init__(self, port: str, baud: int = BAUD):
        import serial

        self.ser = serial.Serial(port, baud, timeout=0.05)
        time.sleep(0.1)
        self.ser.reset_input_buffer()

    def close(self) -> None:
        self.ser.close()

    def _send(self, servo_id: int, instruction: int, params: list[int]) -> None:
        body = [servo_id, len(params) + 2, instruction] + params
        packet = bytes([0xFF, 0xFF] + body + [checksum(body)])
        self.ser.reset_input_buffer()
        self.ser.write(packet)
        self.ser.flush()

    def _receive(self):
        deadline = time.time() + 0.1
        while time.time() < deadline:
            if self.ser.read(1) != b"\xff":
                continue
            if self.ser.read(1) != b"\xff":
                continue
            header = self.ser.read(2)  # id, length
            if len(header) < 2:
                return None
            servo_id, length = header[0], header[1]
            rest = self.ser.read(length)
            if len(rest) < length:
                return None
            err = rest[0]
            data = rest[1:-1]
            if err != 0:
                return None
            return servo_id, data
        return None

    def read_reg(self, servo_id: int, addr: int, length: int):
        self._send(servo_id, 0x02, [addr, length])
        reply = self._receive()
        if reply is None:
            return None
        return int.from_bytes(reply[1], "little")

    def write_reg(self, servo_id: int, addr: int, value: int, length: int) -> bool:
        self._send(servo_id, 0x03, [addr] + list(value.to_bytes(length, "little")))
        return self._receive() is not None


def main() -> None:
    bus = Bus(PORT)
    print(f"Connected on {PORT}")

    found = {}
    for servo_id, name in JOINTS.items():
        pos = bus.read_reg(servo_id, REG_PRESENT_POSITION, 2)
        if pos is not None:
            found[servo_id] = pos
            print(f"  servo {servo_id} ({name:13s}) at {pos:4d}  ~{pos / COUNTS_PER_DEG:5.1f} deg")

    if not found:
        print("No servos answered. Check power supply and port.")
        bus.close()
        sys.exit(1)

    # Hold current pose: gentle accel/speed, torque on, goal = present.
    for servo_id, pos in found.items():
        bus.write_reg(servo_id, REG_ACCELERATION, 20, 1)
        bus.write_reg(servo_id, REG_GOAL_SPEED, 300, 2)
        bus.write_reg(servo_id, REG_GOAL_POSITION, pos, 2)
        bus.write_reg(servo_id, REG_TORQUE_ENABLE, 1, 1)

    home = dict(found)

    def move_to(servo_id: int, target: int) -> None:
        bus.write_reg(servo_id, REG_GOAL_POSITION, max(30, min(4065, target)), 2)

    # 1) wrist wiggle ~ +/-8 deg
    amp = int(8 * COUNTS_PER_DEG)
    print("Wrist wiggle...")
    t0 = time.time()
    while (t := time.time() - t0) < 2.5:
        move_to(5, home[5] + int(amp * math.sin(2 * math.pi * 0.8 * t)))
        time.sleep(0.02)
    move_to(5, home[5])
    time.sleep(0.4)

    # 2) slight base turn ~ +/-5 deg
    amp = int(5 * COUNTS_PER_DEG)
    print("Base turn...")
    t0 = time.time()
    while (t := time.time() - t0) < 2.5:
        move_to(1, home[1] + int(amp * math.sin(2 * math.pi * 0.5 * t)))
        time.sleep(0.02)
    move_to(1, home[1])
    time.sleep(0.6)

    print("Done. Arm stays holding this pose (torque on).")
    bus.close()


if __name__ == "__main__":
    main()

"""Diagnose why the arm will not move: read torque/goal/limits, then test a move."""

import sys
import time

import serial

PORT = sys.argv[1] if len(sys.argv) > 1 else "/dev/tty.usbmodem5B790812561"
BAUD = 1_000_000

REGS = {
    "firmware": (1, 1),
    "id": (5, 1),
    "min_angle": (9, 2),
    "max_angle": (11, 2),
    "mode": (33, 1),
    "torque_enable": (40, 1),
    "acceleration": (41, 1),
    "goal_position": (42, 2),
    "goal_speed": (46, 2),
    "present_position": (56, 2),
    "present_load": (60, 2),
    "voltage": (62, 1),
    "temperature": (63, 1),
}


def checksum(body):
    return (~sum(body)) & 0xFF


class Bus:
    def __init__(self, port, baud=BAUD):
        self.ser = serial.Serial(port, baud, timeout=0.05)
        time.sleep(0.1)
        self.ser.reset_input_buffer()

    def close(self):
        self.ser.close()

    def _send(self, sid, instr, params):
        body = [sid, len(params) + 2, instr] + list(params)
        self.ser.reset_input_buffer()
        self.ser.write(bytes([0xFF, 0xFF] + body + [checksum(body)]))
        self.ser.flush()

    def _receive(self):
        deadline = time.time() + 0.15
        while time.time() < deadline:
            while self.ser.read(1) != b"\xff":
                if time.time() > deadline:
                    return None
            if self.ser.read(1) != b"\xff":
                continue
            header = self.ser.read(2)
            if len(header) < 2:
                return None
            sid, length = header[0], header[1]
            rest = self.ser.read(length)
            if len(rest) < length:
                return None
            return sid, rest[0], rest[1:-1]  # id, error, data
        return None

    def read(self, sid, addr, length):
        self._send(sid, 0x02, [addr, length])
        r = self._receive()
        if r is None:
            return None, "no reply"
        if r[1] != 0:
            return None, f"error {r[1]}"
        return int.from_bytes(r[2], "little"), None

    def write(self, sid, addr, value, length):
        self._send(sid, 0x03, [addr] + list(value.to_bytes(length, "little")))
        r = self._receive()
        if r is None:
            return "no reply"
        if r[1] != 0:
            return f"error {r[1]}"
        return None


bus = Bus(PORT)
print(f"{PORT}\n")

for sid in (1, 5):
    print(f"--- servo {sid} ---")
    for name, (addr, length) in REGS.items():
        val, err = bus.read(sid, addr, length)
        if err:
            print(f"  {name:18s} {err}")
        else:
            extra = ""
            if name.endswith("position"):
                extra = f"  ({val / 11.3778:.1f} deg)"
            print(f"  {name:18s} {val:6d}{extra}")

    print("  writing torque_enable=1 ...", bus.write(sid, 40, 1, 1) or "ok")
    time.sleep(0.05)
    tq, _ = bus.read(sid, 40, 1)
    print(f"  torque_enable now {tq}")

    present, _ = bus.read(sid, 56, 2)
    print(f"  commanding +_300 counts from {present} ...")
    for delta in (150, 300):
        bus.write(sid, 42, present + delta, 2)
        time.sleep(1.0)
        now, _ = bus.read(sid, 56, 2)
        print(f"    goal={present + delta:5d} present={now}  moved {now - present:+d} counts")
    bus.write(sid, 42, present, 2)
    time.sleep(1.0)
    back, _ = bus.read(sid, 56, 2)
    print(f"  restored goal, present={back}")
    print()

bus.close()

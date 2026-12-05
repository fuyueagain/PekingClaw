"""Prompt an SO-ARM101 wrist wave from a Mac terminal."""

import argparse
from contextlib import closing
import fcntl
from glob import glob
import math
import os
import select
import struct
import termios
import time
import tty

BAUD = 1_000_000
IOSSIOSPEED = 0x80045402
REG_TORQUE_ENABLE = 40
REG_ACCELERATION = 41
REG_PRESENT_POSITION = 56
REG_MIN_POSITION = 9
REG_MAX_POSITION = 11
REG_OPERATING_MODE = 33
REG_PRESENT_VOLTAGE = 62
WRIST_ID = 5
COUNTS_PER_REV = 4096

JOINTS = {
    1: "shoulder_pan",
    2: "shoulder_lift",
    3: "elbow_flex",
    4: "wrist_flex",
    5: "wrist_roll",
    6: "gripper",
}


def checksum(body: bytes) -> int:
    return (~sum(body)) & 0xFF


class Bus:
    def __init__(self, port: str):
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(self.fd, termios.TIOCEXCL)
            tty.setraw(self.fd)
            settings = termios.tcgetattr(self.fd)
            settings[2] = termios.CS8 | termios.CLOCAL | termios.CREAD
            settings[4] = settings[5] = termios.B9600
            termios.tcsetattr(self.fd, termios.TCSANOW, settings)
            fcntl.ioctl(self.fd, IOSSIOSPEED, struct.pack("I", BAUD))
        except BaseException:
            os.close(self.fd)
            raise

    def close(self) -> None:
        os.close(self.fd)

    def _exchange(
        self, servo_id: int, instruction: int, params: bytes, reply_size: int
    ) -> bytes:
        body = bytes([servo_id, len(params) + 2, instruction]) + params
        packet = b"\xff\xff" + body + bytes([checksum(body)])
        termios.tcflush(self.fd, termios.TCIFLUSH)
        if os.write(self.fd, packet) != len(packet):
            raise OSError("Incomplete write to servo bus")

        deadline = time.monotonic() + 0.15
        response = bytearray()
        header = bytes([255, 255, servo_id, reply_size + 2])
        while (remaining := deadline - time.monotonic()) > 0:
            if not select.select([self.fd], [], [], remaining)[0]:
                break
            response.extend(os.read(self.fd, 256))
            if response.startswith(packet):
                del response[:len(packet)]
            offset = response.find(header)
            if offset < 0 or len(response) < offset + reply_size + 6:
                continue
            frame = response[offset + 2 : offset + reply_size + 6]
            if checksum(frame[:-1]) != frame[-1]:
                del response[:offset + 1]
                continue
            if frame[2]:
                raise OSError(f"Servo {servo_id} reported status 0x{frame[2]:02x}")
            return bytes(frame[3:-1])
        raise TimeoutError(f"No valid reply from servo {servo_id}")

    def read_reg(self, servo_id: int, address: int, size: int) -> int:
        result = self._exchange(servo_id, 2, bytes([address, size]), size)
        return int.from_bytes(result, "little")

    def write_reg(self, servo_id: int, address: int, data: bytes) -> None:
        self._exchange(servo_id, 3, bytes([address]) + data, 0)


def find_port() -> str:
    ports = sorted(glob("/dev/cu.usbmodem*") + glob("/dev/cu.wchusbserial*"))
    if len(ports) != 1:
        raise ValueError("Pass the arm's /dev/cu.* port explicitly.")
    return ports[0]


def wave(bus: Bus) -> None:
    home = bus.read_reg(WRIST_ID, REG_PRESENT_POSITION, 2)
    low = bus.read_reg(WRIST_ID, REG_MIN_POSITION, 2)
    high = bus.read_reg(WRIST_ID, REG_MAX_POSITION, 2)
    mode = bus.read_reg(WRIST_ID, REG_OPERATING_MODE, 1)
    amplitude = round(7 * COUNTS_PER_REV / 360)
    if mode != 0 or not 0 <= low <= home - amplitude <= home + amplitude <= high < COUNTS_PER_REV:
        raise ValueError("Put the wrist in a relaxed middle position and check its position mode.")

    def move_to(position: int) -> None:
        # The consecutive registers are acceleration, position, time, and speed.
        data = struct.pack("<BHHH", 12, position, 0, 180)
        bus.write_reg(WRIST_ID, REG_ACCELERATION, data)

    torque_was_on = bus.read_reg(WRIST_ID, REG_TORQUE_ENABLE, 1)
    lowest = highest = home
    try:
        move_to(home)
        if not torque_was_on:
            bus.write_reg(WRIST_ID, REG_TORQUE_ENABLE, b"\x01")
        start = time.monotonic()
        while (elapsed := time.monotonic() - start) < 3.2:
            target = home + round(amplitude * math.sin(2 * math.pi * elapsed / 1.6))
            move_to(target)
            position = bus.read_reg(WRIST_ID, REG_PRESENT_POSITION, 2)
            lowest = min(lowest, position)
            highest = max(highest, position)
            time.sleep(0.04)
        move_to(home)
        time.sleep(0.4)
        final_position = bus.read_reg(WRIST_ID, REG_PRESENT_POSITION, 2)
    finally:
        if not torque_was_on:
            bus.write_reg(WRIST_ID, REG_TORQUE_ENABLE, b"\x00")

    if home - lowest < amplitude // 2 or highest - home < amplitude // 2:
        voltage = bus.read_reg(WRIST_ID, REG_PRESENT_VOLTAGE, 1) / 10
        raise OSError(
            f"Wrist did not complete the wave. Encoder range {lowest}–{highest} "
            f"around {home}, bus voltage {voltage:.1f} V. "
            "Check the arm's matching DC power adapter."
        )
    if abs(final_position - home) > amplitude // 4:
        raise OSError(f"Wrist stopped at {final_position}, away from its start at {home}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", nargs="?", help="Arm's /dev/cu.* serial device")
    parser.add_argument("--check", action="store_true", help="Read servo positions without motion")
    args = parser.parse_args()

    try:
        port = args.port or find_port()
        with closing(Bus(port)) as bus:
            if args.check:
                for servo_id, joint in JOINTS.items():
                    position = bus.read_reg(servo_id, REG_PRESENT_POSITION, 2)
                    voltage = bus.read_reg(servo_id, REG_PRESENT_VOLTAGE, 1) / 10
                    print(f"{servo_id} {joint}: {position} ({voltage:.1f} V)")
                return

            bus.read_reg(WRIST_ID, REG_PRESENT_POSITION, 2)
            print("Connected. Support the arm on its stand and give the wrist room to turn.")
            print("Type or dictate 'wave', then press Return. Type 'q' to quit.")
            while True:
                command = input("> ").casefold().strip().rstrip(".!?")
                if command in {"q", "quit", "exit"}:
                    return
                if command in {"wave", "please wave", "wave please", "wave hello"}:
                    wave(bus)
                    print("Done waving.")
                elif command:
                    print("Say 'wave' or type 'q'.")
    except (EOFError, KeyboardInterrupt):
        print()
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

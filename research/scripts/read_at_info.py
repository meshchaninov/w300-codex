#!/usr/bin/env python3
"""Read manufacturer/model/firmware via fixed AT queries, no dial/config commands."""
import argparse
import json
import os
import re
import select
import termios
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("port", help="A Sony Ericsson /dev/cu.usbmodem port from probe_usb.py")
args = parser.parse_args()
if not re.fullmatch(r"/dev/cu\.usbmodem[\w.-]+", args.port):
    raise SystemExit("Expected a macOS USB modem callout port")
fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
old = None
try:
    old = termios.tcgetattr(fd)
    raw = termios.tcgetattr(fd)
    raw[0] = 0
    raw[1] = 0
    raw[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    raw[3] = 0
    raw[4] = raw[5] = termios.B115200
    raw[6][termios.VMIN] = 0
    raw[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, raw)
    for command in ("AT", "AT+CGMI", "AT+CGMM", "AT+CGMR"):
        os.write(fd, (command + "\r").encode("ascii"))
        response = bytearray()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            ready, _, _ = select.select([fd], [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            try:
                chunk = os.read(fd, 4096)
            except BlockingIOError:
                continue
            response.extend(chunk)
            if b"\r\nOK\r\n" in response or b"\r\nERROR\r\n" in response:
                break
            if len(response) >= 16384:
                break
        print(json.dumps({"command": command, "response": response.decode("ascii", errors="replace")}), flush=True)
        if command == "AT" and b"OK" not in response:
            raise SystemExit("No AT acknowledgement; no more commands sent")
finally:
    if old is not None:
        termios.tcsetattr(fd, termios.TCSANOW, old)
    os.close(fd)

raise SystemExit("Historical device-specific installer: see docs/PHONE.md. No hardware access in this source archive.")
"""Send one display token to the USB session diagnostic on a W300i."""
import argparse
import re
import secrets
import time

from at_channel_probe import Serial


class LinkSerial(Serial):
    transaction_limit = 12

    @staticmethod
    def command_allowed(command):
        if command in {"AT", "AT+CGMI", "AT+CGMR", "AT*ECODEX=0"}:
            return True
        return bool(re.fullmatch(r"AT\*ECODEX=[12],[1-9][0-9]{0,3}", command))


def exchange(serial, token):
    serial.query("AT")
    if "Sony Ericsson" not in serial.query("AT+CGMI"):
        raise ValueError("Unexpected manufacturer")
    version = serial.query("AT+CGMR")
    if "R4EA031" not in version or "prgCXC1123260_GENERIC_JE" not in version:
        raise ValueError("Unexpected firmware")
    def response(args):
        lines = serial.query("AT*ECODEX=" + args).splitlines()
        return [line.strip() for line in lines if line.strip().startswith("+ELINK:")]
    if response("0") != ["+ELINK:2"]:
        raise RuntimeError("Diagnostic not installed; stopped at version query")
    if response(f"1,{token}") != ["+ELINK:QUEUED"]:
        raise RuntimeError("No open USB session")
    for _ in range(4):
        time.sleep(0.6)
        reply = response(f"2,{token}")
        if reply == ["+ELINK:ACK"]:
            return
        if reply != ["+ELINK:UNAVAILABLE"]:
            raise RuntimeError("Unexpected acknowledgement")
    raise TimeoutError("Screen did not acknowledge the token")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    args = parser.parse_args()
    token = secrets.randbelow(9000) + 1000
    serial = LinkSerial(args.port)
    try:
        exchange(serial, token)
        print(f"Screen acknowledged USB {token:04d}")
    finally:
        serial.close()

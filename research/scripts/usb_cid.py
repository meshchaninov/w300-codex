#!/usr/bin/env python3
"""EMP boot identity queries only; can keep USB handle alive in Python -i.

Protocol source: farid1991/seftool a60d869, src/core/connection.c.
No RAM loader is sent by this script.
"""
import argparse
import atexit
import datetime
import json
import struct
from pathlib import Path
from se_usb import wait_flash


def identify(link):
    greeting = link.read_idle(0.7)
    print(json.dumps({"initial_bytes": greeting.hex()}), flush=True)
    if greeting not in (b"", b"Z"):
        raise RuntimeError("Unexpected initial greeting; no further commands sent")
    results = {}
    # Transport is already known to be USB. K is a serial/USB detection
    # query; on this unit it returned seven FF bytes and the next IC10 was lost.
    for cmd in (b"?", b"IC30", b"IC40"):
        link.write(cmd)
        reply = link.read_idle(2)
        print(json.dumps({"query": cmd.decode(), "reply_hex": reply.hex()}), flush=True)
        results[cmd.decode()] = reply.hex()
        if cmd == b"?":
            if len(reply) != 8 or reply[:4] != bytes.fromhex("80400301"):
                raise RuntimeError("Expected W300 DB2010-family 8040 / EMP 3.1; stopping")
        elif not reply:
            raise RuntimeError("Empty boot response")
    color_reply = bytes.fromhex(results["IC30"])
    cid_reply = bytes.fromhex(results["IC40"])
    if (len(color_reply) != 6 or len(cid_reply) != 6
            or color_reply[:2] != b"c\x04" or cid_reply[:2] != b"c\x04"):
        raise RuntimeError("Short color/CID response")
    color = {1: "BLUE", 2: "BROWN", 4: "RED", 8: "BLACK"}.get(color_reply[2])
    cid = struct.unpack_from("<I", cid_reply, 2)[0]
    result = {"observed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "usb": link.metadata, "boot_queries": results,
              "chip_id": "0x8040", "protocol": "3.1", "phone_cid": cid,
              "certificate_color": color, "ram_loader_uploaded": False,
              "gdfs_backup_created": False}
    out = Path(__file__).resolve().parents[1] / "reports" / "usb-cid.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"identity": result, "report": str(out)}), flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait", type=float, default=300)
    args = parser.parse_args()
    link = wait_flash(args.wait)
    atexit.register(link.close)
    identity = identify(link)
    print("USB identity read. Handle remains open until interpreter exits.", flush=True)

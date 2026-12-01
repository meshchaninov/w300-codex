#!/usr/bin/env python3
"""Read macOS USB registry only; never open the phone or send USB requests."""
import argparse
import datetime
import glob
import json
import re
import subprocess
import time
from pathlib import Path


def usb_nodes(text):
    """Parse whitelisted scalar properties without archiving serial numbers."""
    node = {}
    fields = {"idVendor", "idProduct", "USB Product Name", "bDeviceClass",
              "bDeviceSubClass", "bDeviceProtocol"}
    for line in text.splitlines():
        if "+-o " in line:
            if node:
                yield node
            node = {"IORegistryEntryName": line.split("+-o ", 1)[1].split(" <class", 1)[0]}
        match = re.search(r'"([^"]+)" = ("[^"]*"|[0-9]+)$', line)
        if match and match[1] in fields:
            value = match[2]
            node[match[1]] = value[1:-1] if value.startswith('"') else int(value)
    if node:
        yield node


def snapshot():
    result = subprocess.run(
        ["ioreg", "-p", "IOUSB", "-l", "-w", "0"], check=True, capture_output=True, text=True
    )
    devices = []
    for node in usb_nodes(result.stdout):
        product = node.get("USB Product Name", node.get("IORegistryEntryName", ""))
        # Boot mode need not retain the running phone's Sony Ericsson vendor ID.
        # Include this explicitly observed name without inventing its VID/PID.
        flash_candidate = product == "USB Flash Device" or product.startswith("USB Flash Device@")
        if node.get("idVendor") != 0x0FCE and not flash_candidate:
            continue
        # Deliberately omit USB serial/IMEI, device signatures and other devices.
        devices.append({
            "product": product,
            "vendor_id": "0x%04x" % node["idVendor"] if "idVendor" in node else None,
            "product_id": "0x%04x" % node["idProduct"] if "idProduct" in node else None,
            "flash_device_name_candidate": flash_candidate,
            "device_class": node.get("bDeviceClass"),
            "device_subclass": node.get("bDeviceSubClass"),
            "device_protocol": node.get("bDeviceProtocol"),
        })
    return {
        "observed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "sony_ericsson_usb_devices": devices,
        "candidate_serial_ports": sorted(
            p for p in glob.glob("/dev/cu.*")
            if re.search(r"usbmodem|usbserial|sony|ericsson", p, re.IGNORECASE)
        ),
        "phone_volume_mounted": Path("/Volumes/PHONE").is_mount(),
        "method": "macOS I/O Registry; no device commands",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", type=float, default=0, help="Watch changes for N seconds")
    parser.add_argument("--output", type=Path, help="Write observations as JSON Lines")
    args = parser.parse_args()
    deadline = time.monotonic() + args.watch
    last = None
    while True:
        data = snapshot()
        state = {k: v for k, v in data.items() if k != "observed_at"}
        if state != last:
            line = json.dumps(data, ensure_ascii=False)
            print(line, flush=True)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                with args.output.open("a", encoding="utf-8") as output:
                    output.write(line + "\n")
            last = state
        if time.monotonic() >= deadline:
            break
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))


if __name__ == "__main__":
    main()


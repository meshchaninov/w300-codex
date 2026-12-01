#!/usr/bin/env python3
"""Build a standalone ARM ElfPack demo. Does not access the phone."""
from pathlib import Path
import hashlib
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "native"
OUT.mkdir(parents=True, exist_ok=True)
for tool in ("arm-none-eabi-as", "arm-none-eabi-ld", "arm-none-eabi-readelf"):
    if not shutil.which(tool):
        raise SystemExit("Missing tool: " + tool)
subprocess.run(["arm-none-eabi-as", "-o", str(OUT / "hello.o"), str(ROOT / "native/hello.S")], check=True)
elf = OUT / "HelloCodex.elf"
subprocess.run(["arm-none-eabi-ld", "-n", "--build-id=none", "-T", str(ROOT / "native/hello.ld"),
                "-o", str(elf), str(OUT / "hello.o")], check=True)
subprocess.run(["arm-none-eabi-readelf", "-h", "-l", "-r", str(elf)], check=True)
print("SHA256", hashlib.sha256(elf.read_bytes()).hexdigest())
print("Built:", elf)
print("Experimental: requires compatible ElfPack; not yet tested on the phone.")


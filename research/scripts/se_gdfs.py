"""Read-only GDFS workflow for the observed W300 / DB2010 8040 / RED CID49.

Protocol: farid1991/seftool a60d869, src/emp/v3/{oflash,loader,csloader}.c.
Only the two hash-pinned signed RAM loaders are accepted. No flash write,
erase, GDFS write, RSA bypass, lock reset, or file-system commands are exposed.
The resulting logical GDFS format is seftool's count + variable records.
"""
import datetime
import functools
import hashlib
import json
import operator
import os
import struct
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOADERS = {
    "production": ("db2010_cid00_prodid_p3l.bin",
        "00b283c600546ee2bb2d0e724b2e738244f65662a2285f9b469c092771c65420"),
    "cs": ("db2010_cid49red_cs_r3a010.bin",
        "32735c5965c9c4595c25651557618051e0f7fa88b959905951e27a3a453022de"),
}


def checksum(data):
    return (functools.reduce(operator.xor, data, 0) + 7) & 255


def packet(command, payload=b""):
    raw = struct.pack("<BBH", 0x89, command, len(payload)) + payload
    return raw + bytes([checksum(raw)])


def receive(link, timeout=10):
    deadline = time.monotonic() + timeout
    def read(n):
        return link.read(n, timeout=max(.001, deadline - time.monotonic()))
    prefix = bytearray()
    marker = read(1)
    while marker != b"\x89":
        prefix.extend(marker)
        if bytes(prefix) not in (b"\x06", b"\x00", b">", b"#", b"\x00#", b"\x06\x06"):
            raise ValueError("Unexpected loader frame prefix: " + prefix.hex())
        marker = read(1)
    header = marker + read(3)
    length = struct.unpack_from("<H", header, 2)[0]
    payload = read(length)
    trailer = read(1)
    if trailer[0] != checksum(header + payload):
        raise ValueError("Loader packet checksum mismatch")
    return header[1], payload, bytes(prefix) + header + payload + trailer


def loader_sections(kind):
    name, expected = LOADERS[kind]
    raw = (ROOT / "tools/seftool/loader" / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("RAM loader hash mismatch: " + name)
    hlen = 0x380
    plen = struct.unpack_from("<I", raw, 0x228)[0]
    blen = struct.unpack_from("<I", raw, 0x2e8)[0]
    if hlen + plen + blen != len(raw) or not plen or not blen:
        raise ValueError("Invalid BABE loader section lengths")
    return raw[:hlen], raw[hlen:hlen+plen], raw[hlen+plen:]


def validate_gdfs(raw):
    if len(raw) < 4:
        raise ValueError("Missing GDFS count")
    count = struct.unpack_from("<I", raw)[0]
    if not 1 <= count <= 100000:
        raise ValueError("Invalid GDFS count")
    pos, units = 4, {}
    for _ in range(count):
        if pos + 7 > len(raw):
            raise ValueError("Truncated GDFS record header")
        block, unit, size = struct.unpack_from("<BHI", raw, pos)
        pos += 7
        if size > 1024*1024 or pos + size > len(raw):
            raise ValueError("Truncated or oversized GDFS value")
        key = (block, unit)
        if key in units:
            raise ValueError("Duplicate GDFS unit")
        units[key] = raw[pos:pos+size]
        pos += size
    if pos != len(raw):
        raise ValueError("Trailing GDFS data")
    return units


def model_name(raw):
    # The unit is fixed-size; data after the UCS-2 NUL is not string content.
    for pos in range(0, len(raw) - 1, 2):
        if raw[pos:pos+2] == b"\x00\x00":
            return raw[:pos].decode("utf-16-le")
    raise ValueError("Unterminated GDFS model string")


class BackupSession:
    def __init__(self, link, identity):
        if (identity.get("chip_id"), identity.get("protocol"), identity.get("phone_cid"),
            identity.get("certificate_color")) != ("0x8040", "3.1", 49, "RED"):
            raise ValueError("This workflow only supports the identified 8040 / EMP3.1 / RED49")
        self.loaders = {kind: loader_sections(kind) for kind in LOADERS}
        self.link, self.identity = link, identity
        self.directory = ROOT / "backups" / datetime.datetime.now(datetime.timezone.utc).strftime("w300-%Y%m%dT%H%M%SZ")
        self.directory.parent.mkdir(mode=0o700, exist_ok=True)
        self.directory.mkdir(mode=0o700)
        self.frames = self.directory / "frames"
        self.frames.mkdir(mode=0o700)
        self.frame_number = 0
        self.phase = "boot"
        self.report = {"identity": identity, "status": "incomplete", "loaders": LOADERS,
                       "format": "seftool logical GDFS: LE32 count; records B/LE16/LE32/value",
                       "flash_write_commands_sent": False, "events": []}
        self.save_manifest()

    def save(self, name, raw):
        path = self.directory / name
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        return path

    def save_manifest(self):
        path = self.directory / "manifest.json"
        fd = os.open(path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump(self.report, out, indent=2)
            out.write("\n")

    def event(self, message):
        print(message, flush=True)
        self.report["events"].append({"at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "message": message})
        self.save_manifest()

    def recv(self, expected=None, timeout=10):
        command, payload, raw = receive(self.link, timeout)
        self.frame_number += 1
        self.save("frames/%04d-%02x.bin" % (self.frame_number, command), raw)
        if expected is not None and command != expected:
            raise ValueError("Unexpected reply command %02x, expected %02x" % (command, expected))
        return payload

    def command(self, command, payload=b"", expected=None, timeout=10):
        allowed = False
        if self.phase == "production":
            allowed = (command in (0x0d, 0x24, 0x22) and not payload) or (command == 0x21 and len(payload) == 3)
        elif self.phase == "cs":
            allowed = ((command == 1 and payload in (b"\x09", b"\x08")) or
                       (command == 4 and (payload in (b"\x05", b"\x02") or
                                          len(payload) == 4 and payload[0] == 1)))
        if not allowed:
            raise ValueError("Command outside the read-only allowlist")
        self.link.write(b"\x06")
        self.link.write(packet(command, payload))
        return self.recv(expected, timeout)

    def expect(self, expected):
        actual = self.link.read(len(expected), timeout=10)
        if actual != expected:
            raise ValueError("Loader handshake: expected %s, got %s" % (expected.hex(), actual.hex()))

    def chunks(self, raw):
        for offset in range(0, len(raw), 0x400):
            self.link.write(raw[offset:offset+0x400])

    def production(self):
        if self.phase != "boot":
            raise ValueError("Expected boot phase")
        header, prologue, body = self.loaders["production"]
        self.event("Loading hash-verified production loader into RAM")
        self.link.write(b"QH00")
        self.expect(b"EsB")
        self.link.write(header)
        self.expect(b"EhM")
        self.link.write(b"QA00")
        self.chunks(prologue)
        self.expect(b"EaT")
        self.expect(b"EbS")
        self.link.write(b"QD00")
        self.chunks(body)
        self.expect(b"EdQ")
        hello = self.recv()
        if not any(name in hello for name in (b"PRODUCTION_ID", b"PRODUCTIONID", b"PRODUCTION_LOADER")):
            raise ValueError("Not a production loader greeting")
        self.phase = "production"
        self.event("Production loader running: " + hello.decode("ascii", errors="replace").rstrip("\x00"))
        flash = self.command(0x0d, expected=0x0a)
        if len(flash) != 2:
            raise ValueError("Invalid flash ID response")
        self.report["flash_id"] = flash.hex()
        otp = self.command(0x24)
        if len(otp) < 19 or otp[0] != 0:
            raise ValueError("Invalid OTP response")
        self.save("otp-response.bin", otp)
        self.report["otp"] = {"status": otp[0], "locked": otp[1], "cid": struct.unpack_from("<H", otp, 2)[0],
                              "paf": otp[4], "imei_sha256": hashlib.sha256(otp[5:19]).hexdigest()}
        self.event("Flash ID %s; OTP CID %d" % (flash.hex(), self.report["otp"]["cid"]))
        activated = self.command(0x22, expected=0x1d)
        if activated != b"\x00":
            raise ValueError("Production GDFS activation failed")
        self.read_production_gdfs()

    def read_production_gdfs(self):
        model = model_name(self.read_var(2, 0x0c8f))
        if model not in ("W300", "W300i"):
            raise ValueError("GDFS model does not match W300")
        self.report["model"] = model
        self.event("Verified GDFS model: " + model)
        for unit in (0x0006, 0x000e, 0x0013, 0x0018, 0x00aa):
            self.save("security-00-%04x.bin" % unit, self.read_var(0, unit))
        self.event("Saved five individual security units")

    def read_var(self, block, unit):
        address = struct.pack("<BH", block, unit)
        if self.phase == "production":
            result = self.command(0x21, address)
            if not result or result[0] != 0:
                raise ValueError("Production GDFS read failed")
            return result[1:]
        result = self.command(4, b"\x01" + address, expected=4)
        if len(result) < 2 or result[1] != 0:
            raise ValueError("CS GDFS read failed")
        return result[2:]

    def cs_loader(self):
        if self.phase != "production":
            raise ValueError("Expected production phase")
        self.event("Loading hash-verified CID49 CS loader into RAM")
        for section in self.loaders["cs"]:
            self.link.write(b"\x06")
            for offset in range(0, len(section), 0x7ff):
                chunk = section[offset:offset+0x7ff]
                more = offset + len(chunk) < len(section)
                self.chunks(packet(0x3c, bytes([more]) + chunk))
                if more:
                    self.expect(b"\x06")
            self.recv(expected=0x3d)
        self.link.write(b"\x06")
        hello = self.recv()
        if b"CS_LOADER" not in hello and b"CSLOADER" not in hello:
            raise ValueError("Not a CS loader greeting")
        self.phase = "cs"
        self.event("CS loader running: " + hello.decode("ascii", errors="replace").rstrip("\x00"))
        for command, payload in ((1, b"\x09"), (4, b"\x05")):
            reply = self.command(command, payload, expected=command, timeout=55)
            if len(reply) != 2 or reply[1] != 0:
                raise ValueError("CS/GDFS activation failed")
        model = model_name(self.read_var(2, 0x0c8f))
        if model != self.report["model"]:
            raise ValueError("CS model mismatch")
        self.report["cxc_article"] = self.read_var(2, 0x0ce9).split(b"\x00", 1)[0].decode("ascii")
        self.event("GDFS server ready; " + self.report["cxc_article"])

    def read_all(self, pass_number):
        self.event("Reading all GDFS units, pass %d" % pass_number)
        payload = self.command(4, b"\x02", expected=4, timeout=55)
        raw = bytearray()
        count, seen, pos = None, 0, 4
        partial = self.directory / ("gdfs-pass%d.partial" % pass_number)
        fd = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as out:
            for frame in range(4096):
                if len(payload) < 2 or payload[1] != 0:
                    raise ValueError("GDFS READALL reply status failed")
                chunk = payload[2:]
                if not chunk:
                    raise ValueError("Empty GDFS stream frame")
                raw.extend(chunk)
                out.write(chunk)
                out.flush()
                if len(raw) > 32*1024*1024:
                    raise ValueError("GDFS stream exceeds size limit")
                if count is None and len(raw) >= 4:
                    count = struct.unpack_from("<I", raw)[0]
                    if not 1 <= count <= 100000:
                        raise ValueError("Invalid stated GDFS unit count")
                    self.event("Stated GDFS unit count: %d" % count)
                while count is not None and seen < count and pos + 7 <= len(raw):
                    size = struct.unpack_from("<I", raw, pos+3)[0]
                    if size > 1024*1024:
                        raise ValueError("Oversized GDFS record")
                    if pos + 7 + size > len(raw):
                        break
                    pos += 7 + size
                    seen += 1
                if count is not None and seen == count:
                    validate_gdfs(raw)
                    os.fsync(out.fileno())
                    break
                self.link.write(b"\x06")
                payload = self.recv(expected=4, timeout=55)
            else:
                raise ValueError("GDFS stream frame limit exceeded")
        final = self.directory / ("gdfs-pass%d.bin" % pass_number)
        partial.rename(final)
        if final.read_bytes() != raw:
            raise OSError("Backup disk readback mismatch")
        self.event("Pass %d validated: %d units, %d bytes" % (pass_number, count, len(raw)))
        return bytes(raw)

    def run(self):
        try:
            self.production()
        except BaseException as exc:
            self.report["failure"] = type(exc).__name__ + ": " + str(exc)
            self.report["phase_at_failure"] = self.phase
            self.save_manifest()
            raise
        return self.finish()

    def finish(self):
        try:
            self.cs_loader()
            first = self.read_all(1)
            second = self.read_all(2)
            if validate_gdfs(first) != validate_gdfs(second):
                raise ValueError("Two GDFS reads differ; valid individual copies retained")
            units = validate_gdfs(first)
            for unit in (0x0006, 0x000e, 0x0013, 0x0018, 0x00aa):
                if units.get((0, unit)) != (self.directory / ("security-00-%04x.bin" % unit)).read_bytes():
                    raise ValueError("Full GDFS does not match independently read security unit")
            self.save("GDFS_W300.bin", first)
            self.report["backup"] = {"file": "GDFS_W300.bin", "bytes": len(first),
                                     "units": len(validate_gdfs(first)), "sha256": hashlib.sha256(first).hexdigest(),
                                     "two_reads_equal": first == second, "two_unit_maps_equal": True,
                                     "security_units_match_production_reads": True}
            # A missing shutdown response must not relabel a verified backup as
            # incomplete. Track data integrity separately from device termination.
            self.report["status"] = "backup_verified"
            self.save_manifest()
            try:
                reply = self.command(1, b"\x08", expected=1)
                self.report["termination"] = {"response_received": True, "reply_hex": reply.hex()}
            except (TimeoutError, RuntimeError, ValueError) as exc:
                self.report["termination"] = {"response_received": False, "error": str(exc)}
                self.event("Backup verified; shutdown unconfirmed. Unplug USB before powering on.")
            self.event("GDFS backup complete: " + str(self.directory / "GDFS_W300.bin"))
            return self.report
        except BaseException as exc:
            self.report["failure"] = type(exc).__name__ + ": " + str(exc)
            self.report["phase_at_failure"] = self.phase
            self.save_manifest()
            raise


def backup(link, identity):
    session = BackupSession(link, identity)
    return session.run()

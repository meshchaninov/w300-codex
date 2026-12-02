"""Offline, exact-R4EA031 HID prompt bypass. No device access.

Incoming HID requests follow the stock disconnect page, not the accept dialog.
The disconnect page retains its asynchronous request/completion but omits GUI.
"""
import hashlib,json,struct
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/hid-reject'
MAIN_BASE=0x44140000
SECTOR_BASE=0x45500000
SECTOR_SIZE=0x40000
MAIN_SHA='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
CHANGES=((0x455281a8,bytes.fromhex('18584d44'),bytes.fromhex('84594d44')),
         (0x455293ec,bytes.fromhex('0021'),bytes.fromhex('18e0')))
def sha(data):return hashlib.sha256(data).hexdigest()
def original_sector():
 raw=(ROOT/'build/main.raw').read_bytes()
 if sha(raw)!=MAIN_SHA:raise ValueError('MAIN image changed')
 start=SECTOR_BASE-MAIN_BASE;return raw[start:start+SECTOR_SIZE]
def candidate(base,data):
 if base!=SECTOR_BASE or data!=original_sector():raise ValueError('Complete original HID sector mismatch')
 patched=bytearray(data)
 for addr,old,new in CHANGES:
  at=addr-base
  if patched[at:at+len(old)]!=old or len(old)!=len(new):raise ValueError('HID patch bytes mismatch')
  patched[at:at+len(new)]=new
 return bytes(patched)
def build():
 original=original_sector();patched=candidate(SECTOR_BASE,original)
 OUT.mkdir(exist_ok=True,parents=True)
 (OUT/'sector-original.bin').write_bytes(original)
 (OUT/'sector-patched.bin').write_bytes(patched)
 plan=dict(firmware='W300 R4EA031 GENERIC_JE RED49',main_sha256=MAIN_SHA,
  sector_base=SECTOR_BASE,sector_bytes=SECTOR_SIZE,original_sha256=sha(original),patched_sha256=sha(patched),
  patches=[dict(address=a,original=o.hex(),patched=n.hex()) for a,o,n in CHANGES],
  changed_bytes=sum(a!=b for a,b in zip(original,patched)),phone_written=False,
  intent='Incoming HID requests enter stock disconnect page directly; omit its GUI; preserve async disconnect and completion.')
 (OUT/'plan.json').write_text(json.dumps(plan,indent=2)+'\n');return plan
if __name__=='__main__':print(json.dumps(build(),indent=2))

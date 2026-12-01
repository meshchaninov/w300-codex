"""Exact v3 -> v4 resident worker update; preserve full sector rollback/readback."""
import json
import struct
from build_bt_owner_loader import ROOT,OUT,BASE,TABLE,MENU_TABLE,PINS,baseline,sha
from se_ram_loader import RamLoaderInstaller,babe,ALLOWED,SECTOR

CODE_SHA='6e62d8d780ebb86a3f680802e6a5f7dfdcc6105e3f9916a1ba9f5a86661079ee'
CODE_BYTES=6284
SECTOR_PINS={0x45640000:'aeb1ea5a27a97391dbf2d3daf4a89263851c8695bc2962413d09303f4edadef2',
  0x44540000:'cc9002a27ca32db9edcff4c986973c3ef810dca976c108243170cc46383abf4e',
  0x443c0000:'4b3befd23828ddbb41958fd2949e819032d99e4e75295c1f1d2d8e51e7a79175'}

def candidate(base,original):
    if base not in PINS or original!=baseline(base):raise ValueError('Complete installed v3 sector mismatch')
    code=(OUT/'RamLoader.bin').read_bytes()
    if len(code)!=CODE_BYTES or sha(code)!=CODE_SHA:raise ValueError('Unreviewed v4 worker binary')
    changes={0x45640000:(BASE,code),
      0x44540000:(MENU_TABLE,bytes.fromhex('60f0674501d86745')),
      0x443c0000:(TABLE,bytes.fromhex('74f06745b1d8674500000000'))}
    address,new=changes[base];at=address-base
    data=bytearray(original);data[at:at+len(new)]=new
    if sha(data)!=SECTOR_PINS[base]:raise ValueError('Unreviewed v4 sector')
    return bytes(data)

def preflight():
    from se_mod import preflight as original_preflight
    original_preflight()
    for base in PINS:
        if candidate(base,baseline(base))!=(OUT/f'sector-{base:08x}.bin').read_bytes():raise ValueError('Candidate drift')
    checks=[(OUT/'integration.json',4),(ROOT/'build/bt-owner-candidate/verification.json',9)]
    for path,count in checks:
        r=json.loads(path.read_text())
        if not r.get('passed') or r.get('tests')!=count:raise ValueError('Worker verification missing')
        if path.name=='integration.json' and r.get('code_sha256')!=CODE_SHA:raise ValueError('Stale loader checks')
    pins=json.loads((OUT/'review-pins.json').read_text())
    for group in ('sources','artifacts'):
        for name,digest in pins[group].items():
            if sha((ROOT/name).read_bytes())!=digest:raise ValueError('Changed since verification: '+name)

class BtOwnerInstaller(RamLoaderInstaller):
    def __init__(self,transport):
        preflight();self.t=transport;self.s=transport.s;self.original={};self.modified={}
    def candidate(self,base,original):return candidate(base,original)

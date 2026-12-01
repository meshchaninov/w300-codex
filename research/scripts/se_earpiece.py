"""Guarded addition of earpiece probe to the phone-tested Hello v1 sectors.

Preserves the existing Hello entry and every byte outside the new code and
unused Menu_Hook_5_Id record. The ordinary initial installer is not reused
for baseline validation: both complete live sectors must match saved v1.
"""
import json
from se_native import NativeInstaller, ALLOWED, SECTOR, babe, digest, ROOT

BASELINE = ROOT / 'backups/w300-20261117T172115Z'
HASHES = {
    0x45640000: '0a01f1abfc977b777b7857c6da3d3e6aa6e337b6c57c50dcef7bb207e9bbdc7a',
    0x44540000: '01bfa185143b171ee3dc0797a18a666832c9aa3f1427326a3bfb13860e40dcdf',
}
CODE_SHA = '5d009ab1482f4ea53780da59abeced03f490c65ce159f0774254e60e8aa5dc5d'
MENU_SHA = '0188f9b7f0956550966acd6f05c34135ee1672f32cd15c3f707e17fa38f55f10'

def changes():
    code = (ROOT / 'build/audio/EarpieceProbe.bin').read_bytes()
    menu = (ROOT / 'build/audio/menu.earpiece.ml').read_bytes()
    if len(code) != 352 or digest(code) != CODE_SHA or digest(menu) != MENU_SHA:
        raise ValueError('Unreviewed earpiece artifacts')
    return [(0x4567c100, b'\xff' * len(code), code),
            (0x4457216c, bytes.fromhex('06fd664455d00d45'), bytes.fromhex('4cc2674501c16745'))]

def baseline(base):
    if base not in HASHES:raise ValueError('Unauthorized sector')
    data = (BASELINE / ('native-patched-%08x.bin' % base)).read_bytes()
    if len(data) != SECTOR or digest(data) != HASHES[base]:raise ValueError('Known-good v1 backup changed')
    return data

def patched(base, original):
    if original != baseline(base):raise ValueError('Sector differs from phone-tested Hello v1')
    data = bytearray(original)
    for address, old, new in changes():
        if base <= address < base + SECTOR:
            pos = address - base
            if data[pos:pos+len(old)] != old:raise ValueError('Earpiece destination occupied')
            data[pos:pos+len(new)] = new
    return bytes(data)

class EarpieceInstaller(NativeInstaller):
    def __init__(self, transport):
        self.t = transport;self.s = transport.s;self.original = {};self.modified = {}
        changes()
        for base in ALLOWED:patched(base, baseline(base))
        emulation = json.loads((ROOT / 'build/audio/earpiece-emulation.json').read_text())
        if len(emulation['cases']) != 7 or not all(c['passed'] for c in emulation['cases']):
            raise ValueError('Earpiece emulation has not passed')
        reply = json.loads((ROOT / 'reports/usb-audio-put-reply.json').read_text())
        if not reply.get('readback_verified') or reply['sha256'] != '21fdba777f32ddc7fd033b811caeb8db183d0bbc5e28aefd084bc949e1d12090':
            raise ValueError('Known reply file has not been transferred and verified')
    def candidate(self, base, original):return patched(base, original)
    def backup(self):
        self.ready();self.t.activate_flash()
        hashes = {}
        for base in ALLOWED:
            original = self.read_sector(base)
            self.s.save('native-original-%08x.bin' % base, original)
            if self.read_sector(base) != original:raise ValueError('Two live sector reads differ')
            modified = self.candidate(base, original)
            self.s.save('native-patched-%08x.bin' % base, modified)
            self.s.save('native-rollback-%08x.mbn' % base, babe(base, original))
            self.s.save('native-install-%08x.mbn' % base, babe(base, modified))
            self.original[base] = original;self.modified[base] = modified
            hashes[hex(base)] = {'original_sha256': digest(original), 'patched_sha256': digest(modified)}
            self.s.event('Earpiece sector %08x read twice; complete baseline matches working Hello v1' % base)
        self.s.report['native_sectors'] = hashes
        self.s.report['native_experiment'] = 'earpiece-probe-v1'
        self.s.event('Both complete rollback images saved before earpiece installation')

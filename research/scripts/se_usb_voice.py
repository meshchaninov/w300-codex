"""Guarded three-sector installation preserving the installed v1 baseline, replacing its unsafe AT filesystem access."""
import json,struct
from build_usb_voice import ROOT,OUT,BASE,TABLE,MENU_TABLE,BASELINES,baseline,sha
from se_native import NativeInstaller,SECTOR
from se_gdfs import packet
from verify_main import blocks
ALLOWED=tuple(BASELINES)
CODE_SHA='c917fc37f91f91d6af312d1e2758dd748fa78c6e979f1fbc7b5d4b5803ce4efa'
CODE_BYTES=5545
MENU_SHA='764700bf4f43936b2d97520aa8dcd268ccbc1c6b3b86e90ff00c265461924f46'
OLD_MENU_SHA=MENU_SHA

def candidate(base,original):
    if original!=baseline(base):raise ValueError('Complete current v5 sector mismatch')
    code=(OUT/'UsbVoice.bin').read_bytes()
    if len(code)!=CODE_BYTES or sha(code)!=CODE_SHA:raise ValueError('Unreviewed USB voice binary')
    previous=(ROOT/'releases/usb-voice-v1/build/usb-voice/UsbVoice.bin').read_bytes()
    if sha(previous)!='e1f0cb1fe754cfdbd1ddda4d134238887d294fe2d3a2fac9e28499dddf8990cf':raise ValueError('Frozen v1 changed')
    old_code=previous+b'\xff'*(CODE_BYTES-len(previous))
    changes={0x45640000:(BASE,old_code,code),
        0x44540000:(MENU_TABLE,bytes.fromhex('34ed674501d86745'),bytes.fromhex('8ced674501d86745')),
        0x443c0000:(TABLE,bytes.fromhex('48ed6745b1d8674500000000'),bytes.fromhex('a0ed6745b1d8674500000000'))}
    address,old,new=changes[base];at=address-base;data=bytearray(original)
    if data[at:at+len(old)]!=old:raise ValueError('Destination occupied')
    data[at:at+len(new)]=new
    return bytes(data)

def babe(base,data):
    if base not in ALLOWED or len(data)!=SECTOR:raise ValueError('Unauthorized erase sector')
    header=bytearray(0x384);header[:4]=b'\xba\xbe\x00\x03';struct.pack_into('<I',header,0x2e8,4)
    return bytes(header)+b''.join(struct.pack('<II',base+i,65536)+data[i:i+65536] for i in range(0,SECTOR,65536))

def preflight():
    from se_mod import preflight as original_preflight
    original_preflight()
    for base in ALLOWED:
        if candidate(base,baseline(base))!=(OUT/f'sector-{base:08x}.bin').read_bytes():raise ValueError('Candidate changed')
    if sha((OUT/'menu.usb-voice.ml').read_bytes())!=MENU_SHA:raise ValueError('Menu changed')
    report=json.loads((OUT/'emulation.json').read_text())
    if report.get('code_sha256')!=CODE_SHA or report.get('registry_lookups_executed')!=279 or not report.get('passed'):raise ValueError('ARM verification missing')
    if not report.get('AT_filesystem_calls_forbidden_by_emulator'):raise ValueError('AT filesystem exclusion missing')
    if len(report.get('cases',[]))!=22 or not all(c['passed'] for c in report['cases']):raise ValueError('Incomplete lifecycle checks')
    host=json.loads((OUT/'host-tests.json').read_text())
    if host.get('code_sha256')!=CODE_SHA or not host.get('passed') or host.get('tests')!=7 or host.get('host_sha256')!=sha((ROOT/'scripts/usb_voice_host.py').read_bytes()):raise ValueError('Host integration checks missing or stale')

class UsbVoiceInstaller(NativeInstaller):
    def __init__(self,transport):
        preflight();self.t=transport;self.s=transport.s;self.original={};self.modified={}
    def candidate(self,base,original):return candidate(base,original)
    def read(self,addr,size):
        self.ready()
        if size!=65536 or addr%65536 or addr&~(SECTOR-1) not in ALLOWED:
            raise ValueError('Read outside USB voice sectors')
        self.t.send(0x32,struct.pack('<II',addr,addr+size));self.s.expect(b'\x06')
        data=bytearray()
        while len(data)<size:
            reply=self.s.recv(0x33,60)
            if len(reply)<=6 or struct.unpack_from('<I',reply,2)[0]!=addr+len(data):
                raise ValueError('Flash read address mismatch')
            data.extend(reply[6:])
            if len(data)<size:self.t.link.write(b'\x06')
        if len(data)!=size:raise ValueError('Flash read length mismatch')
        return bytes(data)
    def backup(self):
        self.ready();self.t.activate_flash();hashes={}
        for base in ALLOWED:
            original=self.read_sector(base)
            self.s.save('voice-original-%08x.bin'%base,original)
            if self.read_sector(base)!=original:raise ValueError('Two live sector reads differ')
            modified=candidate(base,original)
            self.s.save('voice-patched-%08x.bin'%base,modified)
            self.s.save('voice-rollback-%08x.mbn'%base,babe(base,original))
            self.s.save('voice-install-%08x.mbn'%base,babe(base,modified))
            self.original[base]=original;self.modified[base]=modified
            hashes[hex(base)]={'original_sha256':sha(original),'patched_sha256':sha(modified)}
            self.s.event('USB voice sector %08x backed up twice; entire baseline matched'%base)
        self.s.report['usb_voice_sectors']=hashes
        self.s.event('USB voice complete rollback images saved before writes')
    def write_sector(self,base,data):
        self.ready()
        if base not in self.original:raise ValueError('No verified AT sector backup')
        saved=(self.s.directory/('voice-original-%08x.bin'%base)).read_bytes()
        if saved!=self.original[base]:raise ValueError('Backup changed')
        if data not in (saved,candidate(base,saved)):raise ValueError('Unreviewed sector contents')
        raw=babe(base,data)
        if self.t.call(0x0e,raw[:0x384],0x0f)!=b'\0':raise ValueError('Unsigned header refused')
        self.s.report['native_recovery_required']=True
        self.s.report['native_current_sector']=hex(base)
        self.s.report['flash_write_commands_sent']=True
        self.s.event('Writing USB voice sector %08x'%base)
        for addr,chunk,_ in blocks(raw):
            self.t.send(0x10,struct.pack('<II',addr,len(chunk)));self.s.expect(b'\x06')
            for offset in range(0,len(chunk),0x800):
                self.s.chunks(packet(1,chunk[offset:offset+0x800]));self.s.expect(b'\x06')
            if self.s.recv(0x13,90)!=b'\0':raise ValueError('USB voice flash block refused')
        if self.t.call(0x11,expected=0x12,timeout=120)!=b'\0':raise ValueError('Flash finalization refused')
        actual=self.read_sector(base)
        self.s.save('voice-readback-%08x-%s.bin'%(base,sha(data)[:12]),actual)
        if actual!=data:raise ValueError('Full USB voice sector readback mismatch')
        self.s.event('USB voice sector %08x verified byte for byte'%base)
    def install(self):
        if set(self.original)!=set(ALLOWED):raise ValueError('Back up all three USB voice sectors first')
        for base in ALLOWED:
            if self.read_sector(base)!=self.original[base]:raise ValueError('Sector changed since backup')
            self.write_sector(base,self.modified[base])
        self.s.report['native_recovery_required']=False
        self.s.report['usb_voice_installed']=True
        self.s.event('USB voice code and both dispatch hooks installed and verified')

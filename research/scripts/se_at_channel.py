"""Install only the reviewed stateless AT probe on the current earpiece build.

Separate sector allowlist: code 45640000, AT registry 443c0000. Double live
backups, full baseline matching, durable rollback images, code first, registry
last, full readback. GDFS, working menu and existing native entries unchanged.
"""
import json
import struct
from build_at_channel import ROOT, OUT, BASE, TABLE, CURRENT, sha
from se_native import NativeInstaller, SECTOR
from se_gdfs import packet
from verify_main import MAIN, blocks

ALLOWED=(0x45640000,0x443c0000)
CODE_SHA='a58467964b06a851708888e0793fd6f2be61970ffecca982e8109a6d149b8090'
BASELINE_SHA='c0b8be6e643dcc4a641a64fb247d404221703ae526527c3857e2ec02b0d36048'
OLD=bytes.fromhex('cd726744394c924401000000')
NEW=bytes.fromhex('dac4674501c3674500000000')

def baseline(base):
    if base==ALLOWED[0]:
        raw=CURRENT.read_bytes()
        if len(raw)!=SECTOR or sha(raw)!=BASELINE_SHA:raise ValueError('Current earpiece backup changed')
        return raw
    if base==ALLOWED[1]:
        stock={a:d for a,d,_ in blocks(MAIN.read_bytes())}
        return b''.join(stock[base+i] for i in range(0,SECTOR,65536))
    raise ValueError('Unauthorized sector')

def candidate(base,original):
    if original!=baseline(base):raise ValueError('Full live sector differs from expected current firmware')
    code=(OUT/'AtChannel.bin').read_bytes()
    if len(code)!=483 or sha(code)!=CODE_SHA:raise ValueError('Unreviewed AT probe binary')
    data=bytearray(original)
    address,old,new=(BASE,b'\xff'*len(code),code) if base==ALLOWED[0] else (TABLE,OLD,NEW)
    offset=address-base
    if data[offset:offset+len(old)]!=old:raise ValueError('AT probe destination occupied')
    data[offset:offset+len(new)]=new
    return bytes(data)

def babe(base,data):
    if base not in ALLOWED or len(data)!=SECTOR:raise ValueError('Only complete authorized AT probe sectors')
    header=bytearray(0x384);header[:4]=b'\xba\xbe\x00\x03';struct.pack_into('<I',header,0x2e8,4)
    return bytes(header)+b''.join(struct.pack('<II',base+i,65536)+data[i:i+65536] for i in range(0,SECTOR,65536))

def preflight():
    from se_mod import preflight as original_preflight
    original_preflight()
    for base in ALLOWED:candidate(base,baseline(base))
    report=json.loads((OUT/'emulation.json').read_text())
    if report.get('code_sha256')!=CODE_SHA or report.get('registry_lookups_executed')!=279 or not report.get('passed'):
        raise ValueError('Matching AT probe emulation required')
    if len(report.get('cases',[]))!=15 or not all(c['passed'] for c in report['cases']):
        raise ValueError('Native ABI cases incomplete')

class AtChannelInstaller(NativeInstaller):
    def __init__(self,transport):
        preflight();self.t=transport;self.s=transport.s;self.original={};self.modified={}
    def candidate(self,base,original):return candidate(base,original)
    def read(self,addr,size):
        self.ready()
        if size!=65536 or addr%65536 or addr&~(SECTOR-1) not in ALLOWED:
            raise ValueError('Read outside AT probe sectors')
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
            self.s.save('at-original-%08x.bin'%base,original)
            if self.read_sector(base)!=original:raise ValueError('Two live sector reads differ')
            modified=candidate(base,original)
            self.s.save('at-patched-%08x.bin'%base,modified)
            self.s.save('at-rollback-%08x.mbn'%base,babe(base,original))
            self.s.save('at-install-%08x.mbn'%base,babe(base,modified))
            self.original[base]=original;self.modified[base]=modified
            hashes[hex(base)]={'original_sha256':sha(original),'patched_sha256':sha(modified)}
            self.s.event('AT probe sector %08x backed up twice; entire baseline matched'%base)
        self.s.report['at_probe_sectors']=hashes
        self.s.event('AT probe complete rollback images saved before writes')
    def write_sector(self,base,data):
        self.ready()
        if base not in self.original:raise ValueError('No verified AT sector backup')
        saved=(self.s.directory/('at-original-%08x.bin'%base)).read_bytes()
        if saved!=self.original[base]:raise ValueError('Backup changed')
        if data not in (saved,candidate(base,saved)):raise ValueError('Unreviewed sector contents')
        raw=babe(base,data)
        if self.t.call(0x0e,raw[:0x384],0x0f)!=b'\0':raise ValueError('Unsigned header refused')
        self.s.report['native_recovery_required']=True
        self.s.report['native_current_sector']=hex(base)
        self.s.report['flash_write_commands_sent']=True
        self.s.event('Writing AT probe sector %08x'%base)
        for addr,chunk,_ in blocks(raw):
            self.t.send(0x10,struct.pack('<II',addr,len(chunk)));self.s.expect(b'\x06')
            for offset in range(0,len(chunk),0x800):
                self.s.chunks(packet(1,chunk[offset:offset+0x800]));self.s.expect(b'\x06')
            if self.s.recv(0x13,90)!=b'\0':raise ValueError('AT probe flash block refused')
        if self.t.call(0x11,expected=0x12,timeout=120)!=b'\0':raise ValueError('Flash finalization refused')
        actual=self.read_sector(base)
        self.s.save('at-readback-%08x-%s.bin'%(base,sha(data)[:12]),actual)
        if actual!=data:raise ValueError('Full AT probe sector readback mismatch')
        self.s.event('AT probe sector %08x verified byte for byte'%base)
    def install(self):
        if set(self.original)!=set(ALLOWED):raise ValueError('Back up both AT probe sectors first')
        for base in ALLOWED:
            if self.read_sector(base)!=self.original[base]:raise ValueError('Sector changed since backup')
            self.write_sector(base,self.modified[base])
        self.s.report['native_recovery_required']=False
        self.s.report['at_probe_installed']=True
        self.s.event('AT channel probe installed and verified; microphone/voice UI not yet implemented')

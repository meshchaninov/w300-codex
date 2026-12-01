"""Pinned resident RAM-loader installation over the verified RAM v2 baseline."""
import json,struct
from build_ram_loader import ROOT,OUT,BASE,TABLE,MENU_TABLE,BASELINES,baseline,sha
from se_native import NativeInstaller,SECTOR
from se_gdfs import packet
from verify_main import blocks
ALLOWED=tuple(BASELINES)
CODE_SHA='a30ca37e2c7f30e5cca30a4edf054348f4701f7c2bcab275ea39d95a925886bf'
CODE_BYTES=4145
SECTOR_PINS={1164181504: 'bb0f53188416f353924f39d4f403acf1e8c2c652fb0954143ff02779b7d486c3', 1146355712: '1d0454c54945b83998158d13128b864768cdd77aa76080ccec31a4ec8b247514', 1144782848: 'd9d06c70f9f35d9c5a9606075009542c4def0a28bacc72eb1b7efa3b308ad15b'}

def candidate(base,original):
    if base not in ALLOWED or original!=baseline(base):raise ValueError('Complete installed RAM v2 sector mismatch')
    code=(OUT/'RamLoader.bin').read_bytes()
    if len(code)!=CODE_BYTES or sha(code)!=CODE_SHA:raise ValueError('Unreviewed RAM loader binary')
    changes={0x45640000:(BASE,code),
        0x44540000:(MENU_TABLE,bytes.fromhex('14e8674501d86745')),
        0x443c0000:(TABLE,bytes.fromhex('28e86745b1d8674500000000'))}
    address,new=changes[base];at=address-base;data=bytearray(original);data[at:at+len(new)]=new
    if sha(data)!=SECTOR_PINS[base]:raise ValueError('Unreviewed RAM sector')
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
    report=json.loads((OUT/'emulation.json').read_text())
    if report.get('code_sha256')!=CODE_SHA or report.get('registry_lookups_executed')!=279 or not report.get('passed'):raise ValueError('ARM verification missing')
    if not report.get('actual_RAM_machine_code_executed') or not report.get('real_MAIN_AT_parser_and_OSE_wrappers'):raise ValueError('Real ARM execution checks missing')
    if len(report.get('cases',[]))!=25 or not all(c['passed'] for c in report['cases']):raise ValueError('Incomplete lifecycle checks')
    host=json.loads((OUT/'host-tests.json').read_text())
    if host.get('code_sha256')!=CODE_SHA or not host.get('passed') or host.get('tests')!=7 or host.get('host_sha256')!=sha((ROOT/'scripts/ram_loader_host.py').read_bytes()):raise ValueError('Host integration checks missing or stale')
    voice=json.loads((OUT/'voice-tests.json').read_text())
    if not voice.get('passed') or voice.get('resident_sha256')!=CODE_SHA or voice.get('module_sha256')!=sha((OUT/'voice.ram').read_bytes()) or voice.get('host_sha256')!=sha((ROOT/'scripts/ram_voice_host.py').read_bytes()):raise ValueError('Voice regression verification missing or stale')

class RamLoaderInstaller(NativeInstaller):
    def __init__(self,transport):
        preflight();self.t=transport;self.s=transport.s;self.original={};self.modified={}
    def candidate(self,base,original):return candidate(base,original)
    def read(self,addr,size):
        self.ready()
        if size!=65536 or addr%65536 or addr&~(SECTOR-1) not in ALLOWED:
            raise ValueError('Read outside RAM loader sectors')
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
            self.s.save('ram-original-%08x.bin'%base,original)
            if self.read_sector(base)!=original:raise ValueError('Two live sector reads differ')
            modified=self.candidate(base,original)
            self.s.save('ram-patched-%08x.bin'%base,modified)
            self.s.save('ram-rollback-%08x.mbn'%base,babe(base,original))
            self.s.save('ram-install-%08x.mbn'%base,babe(base,modified))
            self.original[base]=original;self.modified[base]=modified
            hashes[hex(base)]={'original_sha256':sha(original),'patched_sha256':sha(modified)}
            self.s.event('RAM loader sector %08x backed up twice; entire baseline matched'%base)
        self.s.report['ram_loader_sectors']=hashes
        self.s.event('RAM loader complete rollback images saved before writes')
    def write_sector(self,base,data):
        self.ready()
        if base not in self.original:raise ValueError('No verified AT sector backup')
        saved=(self.s.directory/('ram-original-%08x.bin'%base)).read_bytes()
        if saved!=self.original[base]:raise ValueError('Backup changed')
        if data not in (saved,self.candidate(base,saved)):raise ValueError('Unreviewed sector contents')
        raw=babe(base,data)
        if self.t.call(0x0e,raw[:0x384],0x0f)!=b'\0':raise ValueError('Unsigned header refused')
        self.s.report['native_recovery_required']=True
        self.s.report['native_current_sector']=hex(base)
        self.s.report['flash_write_commands_sent']=True
        self.s.event('Writing RAM loader sector %08x'%base)
        for addr,chunk,_ in blocks(raw):
            self.t.send(0x10,struct.pack('<II',addr,len(chunk)));self.s.expect(b'\x06')
            for offset in range(0,len(chunk),0x800):
                self.s.chunks(packet(1,chunk[offset:offset+0x800]));self.s.expect(b'\x06')
            if self.s.recv(0x13,90)!=b'\0':raise ValueError('RAM loader flash block refused')
        if self.t.call(0x11,expected=0x12,timeout=120)!=b'\0':raise ValueError('Flash finalization refused')
        actual=self.read_sector(base)
        self.s.save('ram-readback-%08x-%s.bin'%(base,sha(data)[:12]),actual)
        if actual!=data:raise ValueError('Full RAM loader sector readback mismatch')
        self.s.event('RAM loader sector %08x verified byte for byte'%base)
    def install(self):
        if set(self.original)!=set(ALLOWED):raise ValueError('Back up all three RAM loader sectors first')
        for base in ALLOWED:
            if self.read_sector(base)!=self.original[base]:raise ValueError('Sector changed since backup')
            self.write_sector(base,self.modified[base])
        self.s.report['native_recovery_required']=False
        self.s.report['ram_loader_installed']=True
        self.s.event('RAM loader code and both dispatch hooks installed and verified')

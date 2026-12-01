"""Guarded installer for the 140-byte W300 native Codex application.

Only two 256-KiB erase sectors are permitted. The MAIN sector must match
the verified stock image; the 140-byte code destination must be erased.
Both full sectors are read twice and durably saved before any patch write.
Protocol and 0x2019 geometry: original JDFlasher 1002e465..1002e49f,
and seftool src/emp/v3/flash.c:flash_vkp/flash_babe.
"""
import hashlib
import struct
from se_gdfs import packet
from verify_main import MAIN, blocks, ROOT

SECTOR=0x40000
ALLOWED=(0x45640000,0x44540000)  # code first; dispatch table last
CODE_SHA='ee0469261d42e4b4cae322756e282f3a3e678540a6ddcd5d3f8962fc6084edd2'
MENU_SHA='5b7884a5ae434b0a241269ea93ab4c2df671ecd1686f2197a809cd4a97219204'

def digest(data):return hashlib.sha256(data).hexdigest()

def expected_changes():
    code=(ROOT/'build/native/CodexBuiltin.bin').read_bytes()
    if len(code)!=140 or digest(code)!=CODE_SHA:raise ValueError('Unreviewed native code')
    menu=(ROOT/'build/native/menu.native.ml').read_bytes()
    if digest(menu)!=MENU_SHA:raise ValueError('Unreviewed native menu')
    return [(0x4567c000,b'\xff'*140,code),
            (0x44572174,bytes.fromhex('e8fc664455d00d45'),bytes.fromhex('74c0674501c06745'))]

def babe(base,data):
    if base not in ALLOWED or len(data)!=SECTOR:raise ValueError('Only complete authorized sectors')
    header=bytearray(0x384)
    header[:4]=b'\xba\xbe\x00\x03'
    struct.pack_into('<I',header,0x2e8,4)
    return bytes(header)+b''.join(struct.pack('<II',base+i,65536)+data[i:i+65536] for i in range(0,SECTOR,65536))

def patched_sector(base,original):
    if base not in ALLOWED or len(original)!=SECTOR:raise ValueError('Invalid sector')
    data=bytearray(original)
    for address,old,new in expected_changes():
        if base<=address<base+SECTOR:
            pos=address-base
            if data[pos:pos+len(old)]!=old:raise ValueError('Original bytes mismatch at %08x'%address)
            data[pos:pos+len(new)]=new
    return bytes(data)

class NativeInstaller:
    def candidate(self,base,original):
        return patched_sector(base,original)
    def __init__(self,transport):
        self.t=transport;self.s=transport.s;self.original={};self.modified={}
        expected_changes()
    def ready(self):
        if self.t.kind!='flash' or self.s.report.get('boot_restore_required',True):
            raise ValueError('Requires P5G and completed boot restoration')
    def read(self,addr,size):
        self.ready()
        if size!=65536 or addr%65536 or addr&~(SECTOR-1) not in ALLOWED:
            raise ValueError('Read outside authorized native sectors')
        self.t.send(0x32,struct.pack('<II',addr,addr+size));self.s.expect(b'\x06')
        data=bytearray()
        while len(data)<size:
            reply=self.s.recv(0x33,60)
            if len(reply)<=6 or struct.unpack_from('<I',reply,2)[0]!=addr+len(data):
                raise ValueError('Flash read address mismatch')
            data.extend(reply[6:])
            if len(data)<size:self.t.link.write(b'\x06')
        if len(data)!=size:raise ValueError('Flash read size mismatch')
        return bytes(data)
    def read_sector(self,base):
        return b''.join(self.read(base+i,65536) for i in range(0,SECTOR,65536))
    def backup(self):
        self.ready()
        self.t.activate_flash()  # checks exact flash ID 2019
        stock={a:d for a,d,_ in blocks(MAIN.read_bytes())}
        hashes={}
        for base in ALLOWED:
            original=self.read_sector(base)
            self.s.save('native-original-%08x.bin'%base,original)
            if self.read_sector(base)!=original:raise ValueError('Two sector reads differ')
            if base==0x44540000:
                expected=b''.join(stock[base+i] for i in range(0,SECTOR,65536))
                if original!=expected:raise ValueError('Live MAIN sector differs from verified firmware')
            modified=patched_sector(base,original)
            self.s.save('native-patched-%08x.bin'%base,modified)
            self.s.save('native-rollback-%08x.mbn'%base,babe(base,original))
            self.s.save('native-install-%08x.mbn'%base,babe(base,modified))
            self.original[base]=original;self.modified[base]=modified
            hashes[hex(base)]={'original_sha256':digest(original),'patched_sha256':digest(modified)}
            self.s.event('Native sector %08x backed up twice; expected bytes verified'%base)
        self.s.report['native_sectors']=hashes
        self.s.event('Native patch preflight complete; both rollback images saved')
    def write_sector(self,base,data):
        self.ready()
        if base not in self.original:raise ValueError('No verified sector backup')
        saved=(self.s.directory/('native-original-%08x.bin'%base)).read_bytes()
        if saved!=self.original[base]:raise ValueError('Backup changed')
        if data not in (saved,self.candidate(base,saved)):raise ValueError('Unreviewed sector contents')
        raw=babe(base,data)
        if self.t.call(0x0e,raw[:0x384],0x0f)!=b'\0':raise ValueError('Unsigned patch header refused')
        self.s.report['native_recovery_required']=True
        self.s.report['native_current_sector']=hex(base)
        self.s.report['flash_write_commands_sent']=True
        self.s.event('Writing native sector %08x, preserving all unrelated bytes'%base)
        for addr,chunk,_ in blocks(raw):
            self.t.send(0x10,struct.pack('<II',addr,len(chunk)));self.s.expect(b'\x06')
            for offset in range(0,len(chunk),0x800):
                self.s.chunks(packet(1,chunk[offset:offset+0x800]));self.s.expect(b'\x06')
            if self.s.recv(0x13,90)!=b'\0':raise ValueError('Native flash block refused')
        if self.t.call(0x11,expected=0x12,timeout=120)!=b'\0':raise ValueError('Native finalization refused')
        actual=self.read_sector(base)
        self.s.save('native-readback-%08x-%s.bin'%(base,digest(data)[:12]),actual)
        if actual!=data:raise ValueError('Native sector readback mismatch')
        self.s.event('Native sector %08x verified byte for byte'%base)
    def install(self):
        if set(self.original)!=set(ALLOWED):raise ValueError('Back up both sectors before installation')
        for base in ALLOWED:
            if self.read_sector(base)!=self.original[base]:raise ValueError('Sector changed since backup')
            self.write_sector(base,self.modified[base])
        self.s.report['native_recovery_required']=False
        self.s.report['native_code_installed']=True
        self.s.event('Native Codex code and menu dispatch record installed and readback verified')

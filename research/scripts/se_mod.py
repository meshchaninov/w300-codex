"""Narrow W300 RED49 mod transport, separate from the read-only GDFS client.

Reference: original JDFlasher 2012.01.22 w300.xml, DLL boot builder,
and seftool a60d869 EMP v3 loader/flash protocol. No GDFS writes.
"""
import hashlib
import re
import struct
from pathlib import Path
from se_gdfs import ROOT, packet, validate_gdfs
from verify_main import MAIN, REST, blocks

PINS = {
 'signed_flash': ('tools/seftool/loader/db2010_cid49red_flash_r2a007.bin', 'dd5439f1124b636e69dd3796027b400deafde7aadd5b0dbbed5bc03e8e3eee90'),
 'header': ('tools/seftool/loader/2010_header_p3l', '5926068ced5baa2c005672b17b6507213f0a48130e00d5ca5162f3a12cf08e09'),
 'flash': ('tools/seftool/loader/2010_f_p5g', 'b45fd78d4168c506872c8798b142118fbc5f5c04ccad60d835b1326d37ae592b'),
 'fs': ('tools/jdflasher/bin/2010_cs_R3A005', '23315068a0f97e1e95ddcc9e74f652e01800d5b91459824fd31a92855f6c9590'),
 'boot': ('tools/jdflasher/2010_49/4414_p3k.boot', '29f017abcf53e64bdaf92bee05e1515beadc7ad0d960f2592d14eceb50781b04'),
 'ose': ('tools/jdflasher/2010_49/W300.ose', '425d1f1e4b9c562a2a1acb541a94971b01ba5e19fe30274453fe2cc3019d74c5'),
 'hdr': ('tools/jdflasher/2010_49/DB2010cid49Red.hdr', '27f30499fe5b418bb7f143f77eedfed7352925130c5eb09287e84ce0fd56d9e4'),
}
GDFS = ROOT/'backups/your-device/GDFS_W300.bin'
GDFS_SHA = 'SET_FROM_YOUR_VERIFIED_DEVICE_BACKUP'
MAIN_SHA = 'a0a99ed8ef6e9dbdfa709a5d3458330152ece1dfb673d704fd218a41bac1e4f7'

def pinned(kind):
    path, digest = PINS[kind]
    raw = (ROOT/path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('Hash mismatch: '+path)
    return raw

def cert():
    source = (ROOT/'tools/seftool/src/emp/v3/certz.c').read_text()
    matches = re.findall(r'\{CHIPID_DB2010,\s*49,\s*RED,\s*\{(.*?)\}\s*\}', source, re.S)
    if len(matches) != 1: raise ValueError('Missing certificate')
    result = bytes(int(x,16) for x in re.findall(r'0x([0-9A-Fa-f]+)', matches[0]))
    if len(result) != 488: raise ValueError('Bad certificate')
    return result

def check_hashes(raw):
    h = hashlib.sha1(raw[:0x3c]+cert()+raw[0x224:0x300])
    for i, (_, _, record) in enumerate(blocks(raw, partial=True)):
        h.update(record)
        if h.digest()[-1] != raw[0x380+i]:
            raise ValueError('BABE hash mismatch at block '+str(i))

def build_boot():
    hdr, boot, ose = pinned('hdr'), pinned('boot'), pinned('ose')
    # Original JDFlasher DLL 10038ca1..10038ce9 stores IO.fixedspeed and
    # 1843200/baud. IOusb constructor sets fixedspeed=1 at 1003c742.
    # Original DLL 10038d59..10038d64 advances by 0x10008 (seftool lacks +8).
    raw = bytearray(len(hdr)+0x10008+12)
    prefix = hdr+boot+struct.pack('<II', 1, 2)+ose+b'\0'
    raw[:len(prefix)] = prefix
    struct.pack_into('<II', raw, len(hdr)+0x10008, 0x44150000, 4)
    h = hashlib.sha1(raw[:0x3c]+cert()+raw[0x224:0x300])
    pos = len(hdr)
    for i in range(2):
        _, size = struct.unpack_from('<II',raw,pos)
        end = pos+8+size
        for value in range(0xfffff):
            struct.pack_into('<I', raw, end-4, value)
            trial = h.copy(); trial.update(raw[pos:end])
            if trial.digest()[-1] == raw[0x380+i]: break
        else: raise ValueError('Cannot match BABE hash')
        h.update(raw[pos:end]); pos=end
    result=bytes(raw)
    if [(a,len(d)) for a,d,_ in blocks(result,True)] != [(0x44140000,65536),(0x44150000,4)]:
        raise ValueError('Unexpected boot layout')
    check_hashes(result)
    return result

def preflight():
    for key in PINS: pinned(key)
    original = MAIN.read_bytes()
    if hashlib.sha256(original).hexdigest()!=MAIN_SHA: raise ValueError('Original MAIN changed')
    mainmap = {a:d for a,d,_ in blocks(original)}
    rest = REST.read_bytes()
    records = blocks(rest,True)
    if [(a,len(d)) for a,d,_ in records] != [(0x44140000+i*65536,65536) for i in range(4)]:
        raise ValueError('Unexpected REST range')
    for a,d,_ in records:
        if mainmap[a]!=d: raise ValueError('REST differs from original MAIN')
    check_hashes(rest)
    backup=GDFS.read_bytes()
    if hashlib.sha256(backup).hexdigest()!=GDFS_SHA: raise ValueError('GDFS backup changed')
    validate_gdfs(backup)
    return build_boot(), rest

class ModTransport:
    def __init__(self, session):
        self.s=session
        self.link=session.link
        self.boot, self.rest=preflight()
        self.kind=None

    def send(self, command, data=b''):
        self.link.write(b'\x06')
        self.s.chunks(packet(command,data))

    def call(self, command, data=b'', expected=None, timeout=30):
        self.send(command,data)
        return self.s.recv(expected,timeout)

    def activate_flash(self):
        if self.call(0x0d,expected=0x0a)!=b'\x20\x19': raise ValueError('Flash ID mismatch')

    def chain(self,kind):
        if kind not in ('signed_flash','flash','fs'): raise ValueError('Unsupported loader')
        raw=pinned(kind)
        plen=struct.unpack_from('<I',raw,0x228)[0]
        blen=struct.unpack_from('<I',raw,0x2e8)[0]
        if len(raw)!=896+plen+blen: raise ValueError('Loader length mismatch')
        self.s.event('Uploading RAM loader: '+kind)
        for section in (raw[:896],raw[896:896+plen],raw[896+plen:]):
            self.link.write(b'\x06')
            for offset in range(0,len(section),0x7ff):
                chunk=section[offset:offset+0x7ff]
                more=offset+len(chunk)<len(section)
                self.s.chunks(packet(0x3c,bytes([more])+chunk))
                if more:self.s.expect(b'\x06')
            result=self.s.recv(0x3d,30)
            if result!=b'\0': raise ValueError('Loader section refused: '+result.hex())
        self.link.write(b'\x06')
        hello=self.s.recv(timeout=30)
        expected={'signed_flash':b'FLASHLOADER','flash':b'FLASH','fs':b'CS_LOADER'}[kind]
        if expected not in hello: raise ValueError('Unexpected loader greeting: '+repr(hello))
        self.s.event('Loader: '+hello.decode('ascii',errors='replace').strip('\0'))
        self.kind=kind
        if kind=='fs':
            if self.call(1,b'\x09',1,60)!=b'\xff\0': raise ValueError('CS activation failed')
        else:self.activate_flash()

    def enter_patched_boot(self):
        raw=pinned('header'); plen=struct.unpack_from('<I',raw,0x228)[0]
        self.link.write(b'QH00');self.s.expect(b'EsB')
        self.link.write(raw[:896]);self.s.expect(b'EhM')
        self.link.write(b'QA00');self.s.chunks(raw[896:896+plen])
        reply=self.link.read(3,timeout=30)
        if reply==b'F60':
            # JDFlasher qhtry deliberately permits this refusal before <run/>.
            # Verified original DLL 1003266c..1003282d, reports/mod-preflight.json.
            tail=self.link.read(1,timeout=30)
            if tail!=b'O': raise ValueError('Unknown prologue refusal: '+repr(reply+tail))
        elif reply==b'EaT':
            self.s.expect(b'EbS')
        else: raise ValueError('Unknown break-in response: '+repr(reply))
        self.s.event('Break-in prologue reply: '+repr(reply))
        self.link.write(b'R')
        hello=self.s.recv(timeout=30)
        if b'COMPACTPRODUCTION_ID_LOADER P3K, den_po' not in hello:
            raise ValueError('Unexpected break-in loader greeting: '+repr(hello))
        self.s.event('Break-in loader: '+hello.decode('ascii',errors='replace').strip('\0'))
        self.activate_flash()

    def flash(self,what):
        if self.kind not in ('signed_flash','flash'): raise ValueError('Flash loader not active')
        if what not in ('boot','restore'): raise ValueError('Only temporary boot and exact REST allowed')
        raw=self.boot if what=='boot' else self.rest
        records=blocks(raw,True);check_hashes(raw)
        header_len=0x380+struct.unpack_from('<I',raw,0x2e8)[0]
        for start in range(0,header_len,0x800):
            reply=self.call(0x0e,raw[start:min(start+0x800,header_len)],0x0f)
            if reply!=b'\0': raise ValueError('Flash header refused: '+reply.hex())
        self.s.report['flash_write_commands_sent']=True
        self.s.report['boot_restore_required']=True
        self.s.event('Writing '+what+'; restricted range 0x44140000..0x4417ffff')
        for addr,data,_ in records:
            if not 0x44140000<=addr<addr+len(data)<=0x44180000: raise ValueError('Outside boot area')
            self.send(0x10,struct.pack('<II',addr,len(data)))
            self.s.expect(b'\x06')
            for offset in range(0,len(data),0x800):
                self.s.chunks(packet(1,data[offset:offset+0x800]))
                self.s.expect(b'\x06')
            if self.s.recv(0x13,90)!=b'\0': raise ValueError('Flash block refused')
            self.s.event('Flash block written: %08x (%d bytes)'%(addr,len(data)))
        if what=='restore':
            if self.call(0x11,expected=0x12,timeout=120)!=b'\0': raise ValueError('REST finalization failed')
            self.s.report['boot_restore_required']=False
            self.s.event('Original boot area restored; loader accepted REST')
        else:
            self.link.write(b'\x06')
            self.s.event('Temporary boot installed; battery reconnect needed')

    def read_flash(self,addr,size):
        if self.kind!='flash' or not 0x44140000<=addr<addr+size<=0x44180000:
            raise ValueError('Read limited to restored boot area')
        self.send(0x32,struct.pack('<II',addr,addr+size));self.s.expect(b'\x06')
        data=bytearray()
        while len(data)<size:
            reply=self.s.recv(0x33,60)
            if len(reply)<=6 or struct.unpack_from('<I',reply,2)[0]!=addr+len(data):
                raise ValueError('Flash read address/length mismatch')
            data.extend(reply[6:])
            if len(data)<size:self.link.write(b'\x06')
        if len(data)!=size: raise ValueError('Flash read overrun')
        return bytes(data)

    def verify_restored(self):
        for addr,data,_ in blocks(self.rest,True):
            actual=self.read_flash(addr,len(data))
            self.s.save('restored-%08x.bin'%addr,actual)
            if actual!=data: raise ValueError('Restored flash readback mismatch')
        self.s.event('All four restored boot blocks match original MAIN byte for byte')

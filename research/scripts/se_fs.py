"""FSX access using the reviewed seftool CS-loader protocol.

The backup client stays read-only; this module is for explicitly requested
system-menu modification. File mutation is restricted to menu.ml.
"""
import struct
from se_gdfs import packet

MENU = '/tpa/preset/system/menu/menu.ml'
# Original JDFlasher 2012.01.22, DLL 0x1002da5b: PUTFILE attributes 0666.
# 0007 omits owner/group read bits and can make menu.ml inaccessible to MAIN.
MENU_ATTRIBUTES = 0o666

def ucs(value):
    return (value+'\0').encode('utf-16-le')

class FileSystem:
    def __init__(self, session):
        self.session = session
        self.link = session.link
    def call(self, sub, data=b'', timeout=55):
        if sub not in (0x12,0x10,0x08,0x06,0x0d,0x0a,0x0b,0x0c,0x04):
            raise ValueError('Unsupported FS command')
        self.link.write(b'\x06')
        self.link.write(packet(3,bytes([sub])+data))
        return self.reply(timeout)
    def reply(self, timeout=55):
        reply=self.session.recv(expected=3,timeout=timeout)
        if len(reply)<2 or reply[0]!=0xff or reply[1]!=0:
            raise ValueError('FS error: '+reply[:8].hex())
        return reply[2:]
    def start(self):
        self.call(0x12)
        self.call(8,ucs('/'))
    def read(self,path):
        reply=self.call(0x0d,ucs(path))
        if len(reply)<4: raise ValueError('Missing file size')
        size=struct.unpack_from('<I',reply)[0]
        if size>2*1024*1024: raise ValueError('File too large')
        data=bytearray(reply[4:])
        while len(data)<size:
            self.link.write(b'\x06')
            chunk=self.reply()
            if not chunk: raise ValueError('Empty file frame')
            data.extend(chunk)
        if len(data)!=size: raise ValueError('File length mismatch')
        return bytes(data)
    def stat(self,path):
        raw=self.call(6,ucs(path))
        if len(raw)!=24: raise ValueError('Unexpected OSE stat size: '+str(len(raw)))
        mode,nlink,uid,gid,size,access,modify,change=struct.unpack('<HhhhIIII',raw)
        return dict(mode=mode,nlink=nlink,uid=uid,gid=gid,size=size,
                    access=access,modify=modify,change=change)

    def repair_menu_permissions(self,expected):
        import hashlib
        if hashlib.sha256(expected).hexdigest()!='35a23186eca2e39f5a3b5857bc83eabac7f344b4dd855f933b738f2a331faf40':
            raise ValueError('Permission repair restricted to the installed Codex menu')
        current=self.read(MENU)
        if current!=expected:raise ValueError('Menu differs from installed version; inspect before repair')
        before=self.stat(MENU)
        self.session.save('menu.before-permissions.ml',current)
        self.session.report['menu_stat_before']=before
        self.session.report['menu_repair_incomplete']=True
        self.session.event('Rewriting identical Codex menu with original JDFlasher permissions 0666')
        self.call(4,ucs(MENU))
        self._put_menu(current)
        if self.read(MENU)!=current:raise ValueError('Permission repair readback mismatch')
        after=self.stat(MENU)
        if after['mode']&0o777!=MENU_ATTRIBUTES or after['size']!=len(current):
            raise ValueError('Permission repair stat mismatch: '+repr(after))
        self.session.save('menu.after-permissions.ml',self.read(MENU))
        self.session.report['menu_stat_after']=after
        self.session.report['menu_repair_incomplete']=False
        self.session.event('Codex menu bytes preserved; permissions 0666 verified on phone')
    def replace_menu(self, data, expected_old):
        import xml.etree.ElementTree as ET
        ET.fromstring(data)
        saved=self.session.directory/'menu.original.ml'
        if not saved.exists() or saved.read_bytes()!=expected_old:
            raise ValueError('Original menu must be backed up before replacement')
        if self.read(MENU)!=expected_old:
            raise ValueError('Menu changed since backup; refusing replacement')
        self.session.save('menu.codex.ml',data)
        self.session.report['menu_restore_required']=True
        self.session.event('Replacing backed-up menu.ml with Codex labels')
        try:
            self.call(4,ucs(MENU))
            self._put_menu(data)
            if self.read(MENU)!=data:
                raise ValueError('Written menu readback mismatch')
        except Exception as error:
            self.session.event('Menu replacement failed; attempting original-menu rollback')
            try:
                try:self.call(4,ucs(MENU))
                except ValueError:pass
                self._put_menu(expected_old)
                if self.read(MENU)!=expected_old: raise ValueError('Rollback readback mismatch')
                self.session.report['menu_restore_required']=False
                self.session.event('Original menu restored and verified')
            except Exception as rollback:
                self.session.event('Menu rollback needs recovery: '+str(rollback))
                raise RuntimeError('Menu write and rollback both failed; keep session open') from error
            raise
        self.session.report['menu_restore_required']=False
        self.session.report['menu_mod_written_and_readback_verified']=True
        self.session.event('Codex menu written and readback verified')

    def _put_menu(self,data):
        offset=0
        while offset<len(data):
            header=ucs(MENU)+struct.pack('<II',MENU_ATTRIBUTES,len(data)) if offset==0 else b''
            # JDFlasher's first 0x200-byte payload includes the 0x0c opcode.
            maximum=0x200-1-len(header) if offset==0 else 0x400
            chunk=data[offset:offset+maximum]
            self.call(0x0c,header+chunk)
            offset+=len(chunk)

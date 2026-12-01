"""Pinned local v5 -> v6 update. Uses existing full-sector backup/readback.
The filesystem stage is restricted to six reviewed app files and menu.ml."""
import json,struct
from pathlib import Path
from build_local_client import ROOT,OUT,BASE,TABLE,MENU_TABLE,OLD_PINS,baseline,sha
from se_ram_loader import RamLoaderInstaller,ALLOWED,SECTOR,babe
from se_fs import FileSystem,ucs,MENU,MENU_ATTRIBUTES

def pins():return json.loads((OUT/'review-pins.json').read_text())

def candidate(base,original):
    if base not in OLD_PINS or original!=baseline(base):raise ValueError('Installed local v5 sector mismatch')
    review=pins();code=(OUT/'LocalClient.bin').read_bytes()
    if sha(code)!=review['code_sha256']:raise ValueError('Unreviewed local client code')
    symbols=review['symbols']
    changes={0x45640000:(BASE,code),0x44540000:(MENU_TABLE,struct.pack('<II',symbols['conversation_menu_id'],BASE|1)),
        0x443c0000:(TABLE,struct.pack('<III',symbols['codex_at_name'],symbols['codex_at_entry']|1,0))}
    address,data=changes[base];result=bytearray(original);at=address-base;result[at:at+len(data)]=data
    if sha(result)!=review['sectors'][f'{base:08x}']:raise ValueError('Unreviewed local sector')
    return bytes(result)

def preflight():
    from se_mod import preflight as original_preflight
    original_preflight();review=pins()
    for group in ('sources','artifacts'):
        for path,digest in review[group].items():
            if sha((ROOT/path).read_bytes())!=digest:raise ValueError('Changed reviewed file: '+path)
    proof=json.loads((OUT/'verification.json').read_text())
    if not proof.get('passed') or proof['code_sha256']!=review['code_sha256'] or proof['tests']<10:
        raise ValueError('Native local loader verification missing')
    for base in ALLOWED:
        if candidate(base,baseline(base))!=(OUT/f'sector-{base:08x}.bin').read_bytes():raise ValueError('Sector drift')

class LocalInstaller(RamLoaderInstaller):
    def __init__(self,transport):
        preflight();self.t=transport;self.s=transport.s;self.original={};self.modified={}
    def candidate(self,base,original):return candidate(base,original)

class LocalFiles(FileSystem):
    def put_reviewed(self,path,data):
        review=pins();entry=review['files'].get(path)
        if not entry or sha(data)!=entry['sha256'] or len(data)!=entry['bytes']:
            raise ValueError('File outside reviewed local app')
        offset=0
        while offset<len(data):
            header=ucs(path)+struct.pack('<II',MENU_ATTRIBUTES,len(data)) if offset==0 else b''
            limit=0x200-1-len(header) if offset==0 else 0x400
            part=data[offset:offset+limit];self.call(0x0c,header+part);offset+=len(part)

    def install_files(self):
        review=pins()
        self.session.report['local_files_added']=[]
        # Both storage directories must exist before any file mutation.
        for directory in ('/usb/other','/usb/audio'):
            self.stat(directory)
        old_menu=self.read(MENU)
        if sha(old_menu)!=review['old_menu_sha256']:raise ValueError('Unexpected live menu')
        self.session.save('menu.original.ml',old_menu)
        if self.read(MENU)!=old_menu:raise ValueError('Menu changed between reads')
        for path,entry in review['files'].items():
            try:stat=self.stat(path)
            except ValueError as exc:
                if not str(exc).startswith('FS error:'):raise
                stat=None
            if stat is not None:
                prior=self.read(path)
                self.session.save('local-original-'+Path(path).name,prior)
                if sha(prior)!=entry['sha256']:raise ValueError('Existing app filename differs: '+path)
                continue
            data=(ROOT/entry['local']).read_bytes()
            self.session.event('Installing local app file: '+path)
            self.put_reviewed(path,data)
            if self.read(path)!=data:raise ValueError('Local file readback mismatch: '+path)
            stat=self.stat(path)
            if stat['size']!=len(data) or stat['mode']&0o777!=MENU_ATTRIBUTES:raise ValueError('Local file attributes mismatch')
            self.session.report['local_files_added'].append(path)
        self.session.report['local_files_readback_verified']=True
        new=(OUT/'menu.local.ml').read_bytes()
        if sha(new)!=review['menu_sha256']:raise ValueError('Menu drift')
        if new!=old_menu:self.replace_menu(new,old_menu)
        stat=self.stat(MENU)
        if stat['mode']&0o777!=MENU_ATTRIBUTES or stat['size']!=len(new):raise ValueError('Menu attributes mismatch')


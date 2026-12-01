"""Guarded installation of the local auto-record/earpiece loop test.

Preserves the phone-tested AT channel and existing Hello/earpiece code.
This is not the USB voice bridge. Requires explicit hardware validation next.
"""
import json
from build_conversation_probe import ROOT,OUT,BASE,sha
from se_native import NativeInstaller,ALLOWED,SECTOR,babe
from se_mod import preflight as transport_preflight

CODE_SHA='2c9ec81740d1018815b2be2dcd295bfc15a5c32f23757b7452fb864ba393bb3b'
CODE_BYTES=2996
MENU_SHA='c6f6852793d22d9dab61809fb94f99b74b03cbe7d2a82530984e3d86d48526e6'
OLD_MENU_SHA='0188f9b7f0956550966acd6f05c34135ee1672f32cd15c3f707e17fa38f55f10'
BASELINES={
    0x45640000:('backups/w300-20261117T202456Z/native-patched-45640000.bin','f5d7c0fecf96df4cf933faa5d14833ec4a522b2ca2f16bc303f4c255c494bd28'),
    0x44540000:('backups/w300-20261117T202456Z/native-patched-44540000.bin','e1bcd6524760aceb0d369e290d99a1e3dcc01a3c74ee971727c26c4a6c56e5c8'),
}

def baseline(base):
    if base not in BASELINES:raise ValueError('Unauthorized conversation probe sector')
    path,digest=BASELINES[base];data=(ROOT/path).read_bytes()
    if len(data)!=SECTOR or sha(data)!=digest:raise ValueError('Current known firmware backup changed')
    return data

def candidate(base,original):
    if original!=baseline(base):raise ValueError('Full live sector differs from current AT/earpiece firmware')
    code=(OUT/'ConversationProbe.bin').read_bytes()
    if len(code)!=CODE_BYTES or sha(code)!=CODE_SHA:raise ValueError('Unreviewed conversation probe')
    previous=(ROOT/'releases/conversation-probe-v4/ConversationProbe.bin').read_bytes()
    if sha(previous)!='ae4a586f59162688389e3935afcc424e3fe5b33356d5b337e8341e31f4c672d3':
        raise ValueError('Frozen v4 changed')
    if base==0x45640000:
        offset=BASE-base
        if original[offset:offset+len(previous)]!=previous or original[offset+2604:offset+CODE_BYTES]!=b'\xff'*(CODE_BYTES-2604):
            raise ValueError('v4 slot or extension changed')
        a,old,new=BASE,original[offset:offset+CODE_BYTES],code
    else:
        a,old,new=0x44572164,bytes.fromhex('18d0674501c66745'),bytes.fromhex('a0d1674501c66745')
    data=bytearray(original);offset=a-base
    if data[offset:offset+len(old)]!=old:raise ValueError('Conversation probe destination occupied')
    data[offset:offset+len(new)]=new
    return bytes(data)

def preflight():
    transport_preflight()
    if sha((OUT/'menu.conversation.ml').read_bytes())!=MENU_SHA:raise ValueError('Unreviewed menu')
    for base in ALLOWED:candidate(base,baseline(base))
    screen=json.loads((OUT/'emulation.json').read_text())
    recorder=json.loads((ROOT/'reports/recorder-lifecycle-emulation.json').read_text())
    ui=json.loads((ROOT/'reports/conversation-ui-emulation.json').read_text())
    volume=json.loads((ROOT/'reports/conversation-volume-emulation.json').read_text())
    if screen.get('code_sha256')!=CODE_SHA:raise ValueError('Controller emulation code mismatch')
    gain=json.loads((ROOT/'reports/conversation-gain-emulation.json').read_text())
    for result,count in ((screen,23),(recorder,6),(ui,4),(volume,4),(gain,4)):
        if len(result.get('cases',[]))!=count or not all(c['passed'] for c in result['cases']):
            raise ValueError('Required lifecycle tests missing')

class ConversationProbeInstaller(NativeInstaller):
    def __init__(self,transport):
        preflight();self.t=transport;self.s=transport.s;self.original={};self.modified={}
    def candidate(self,base,original):return candidate(base,original)
    def backup(self):
        self.ready();self.t.activate_flash();hashes={}
        for base in ALLOWED:
            original=self.read_sector(base);self.s.save('native-original-%08x.bin'%base,original)
            if self.read_sector(base)!=original:raise ValueError('Two live reads differ')
            modified=candidate(base,original)
            self.s.save('native-patched-%08x.bin'%base,modified)
            self.s.save('native-rollback-%08x.mbn'%base,babe(base,original))
            self.s.save('native-install-%08x.mbn'%base,babe(base,modified))
            self.original[base]=original;self.modified[base]=modified
            hashes[hex(base)]={'original_sha256':sha(original),'patched_sha256':sha(modified)}
            self.s.event('Conversation probe sector %08x backed up twice; complete current baseline matched'%base)
        self.s.report['native_sectors']=hashes
        self.s.report['native_experiment']='local-auto-record-earpiece-probe-v5-stop-ack-instance-dispatch'
        self.s.event('Conversation probe rollback images saved before writes')

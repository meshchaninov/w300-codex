"""Build auto-record/earpiece loop probe OFFLINE; not the Codex voice bridge."""
import json
import struct
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from se_mod import preflight
from build_at_channel import sha

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/conversation-probe'
BASE=0x4567c600

def build():
    preflight();OUT.mkdir(exist_ok=True,parents=True)
    obj,elf,binary=[OUT/n for n in ('probe.o','ConversationProbe.elf','ConversationProbe.bin')]
    subprocess.run(['arm-none-eabi-gcc','-Os','-mcpu=arm7tdmi','-mthumb','-mthumb-interwork',
        '-fshort-wchar','-ffreestanding','-fno-builtin','-fno-common','-fno-unwind-tables','-fno-jump-tables',
        '-fno-asynchronous-unwind-tables','-Wall','-Wextra','-Werror','-fstack-usage',
        '-c',str(ROOT/'native/conversation_probe.c'),'-o',str(obj)],check=True)
    subprocess.run(['arm-none-eabi-ld','--build-id=none','-T',str(ROOT/'native/conversation_probe.ld'),
        '-o',str(elf),str(obj)],check=True)
    subprocess.run(['arm-none-eabi-objcopy','-O','binary','--only-section=.text',str(elf),str(binary)],check=True)
    names={n:int(a,16) for a,t,n in (line.split() for line in subprocess.check_output(['arm-none-eabi-nm',str(elf)],text=True).splitlines())}
    code=binary.read_bytes();assert names['conversation_entry']==BASE and len(code)<8192
    current=(ROOT/'backups/w300-20261117T202456Z/native-patched-45640000.bin').read_bytes()
    assert sha(current)=='f5d7c0fecf96df4cf933faa5d14833ec4a522b2ca2f16bc303f4c255c494bd28'
    previous=(ROOT/'releases/conversation-probe-v4/ConversationProbe.bin').read_bytes()
    assert sha(previous)=='ae4a586f59162688389e3935afcc424e3fe5b33356d5b337e8341e31f4c672d3'
    offset=BASE-0x45640000;assert current[offset:offset+len(previous)]==previous
    # v4 occupied2604 bytes; only erased extension space is allowed.
    assert current[offset+2604:offset+max(2604,len(code))]==b'\xff'*max(0,len(code)-2604)
    assert BASE+len(code)<=0x45680000
    menu=(ROOT/'build/audio/menu.earpiece.ml').read_bytes()
    assert sha(menu)=='0188f9b7f0956550966acd6f05c34135ee1672f32cd15c3f707e17fa38f55f10'
    assert b'CodexLoop' not in menu and b'Menu_Hook_4_Id' not in menu
    item='''            <element id="CodexLoop">
              <label type="name"><text>Auto record test</text></label>
              <icon pos="left" source="internal">ENTERTAINMENT_MENU_SOUNDRECORDER_ICN</icon>
              <link type="internal"/>
            </element>
'''.replace('\n','\r\n').encode()
    needle=b'            <element id="SoundRecorder">';assert menu.count(needle)==1
    changed=menu.replace(needle,item+needle)
    before,after=ET.fromstring(menu),ET.fromstring(changed)
    added=after.find('.//element[@id="CodexLoop"]');next(p for p in after.iter() if added in list(p)).remove(added)
    def shape(e):return (e.tag,e.attrib,(e.text or '').strip(),[shape(c) for c in e])
    assert shape(before)==shape(after)
    (OUT/'menu.conversation.ml').write_bytes(changed)
    report={'status':'built_not_installed','revision':5,'code_sha256':sha(code),'code_bytes':len(code),
        'base':BASE,'entry':BASE|1,'symbols':names,'hardware_verified':False,
        'behavior':'Record 5 sec, request stop, await stop event, release recorder, wait 1 sec, play through instance AudioControl dispatch. Back requests cancellation and waits for pending acquire/stop acknowledgement.',
        'usb_audio_implemented':False,'codex_answer_implemented':False,
        'menu_sha256':sha(changed),'menu_bytes':len(changed),
        'table':0x44572164,'table_old':'18d0674501c66745',
        'table_new':struct.pack('<II',names['conversation_menu_id'],BASE|1).hex()}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n')
    print({k:v for k,v in report.items() if k!='symbols'})

if __name__=='__main__':build()

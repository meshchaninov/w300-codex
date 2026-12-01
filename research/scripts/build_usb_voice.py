"""Offline build against the complete hardware-verified v5 sector backups."""
import json, struct, subprocess
from pathlib import Path
from build_at_channel import sha, MAIN_BASE, REGISTRY, COUNT
from se_mod import preflight
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/usb-voice'
BASE=0x4567d800
TABLE=0x443c4fc4
MENU_TABLE=0x44572164
BASELINES={
 0x45640000:('backups/w300-20261117T210533Z/voice-patched-45640000.bin','9cd91133d642ebb76b6973f06cc2f6fbf2b1da5eaaa42bf6e7f1b1296d2cec30'),
 0x44540000:('backups/w300-20261117T210533Z/voice-patched-44540000.bin','69ae9fce106e4df2ead1f7085a9cc85bf67e290a6f030af487bd6b8f76102fa6'),
 0x443c0000:('backups/w300-20261117T210533Z/voice-patched-443c0000.bin','7f2fba202ec838f41d6de964ea6ac26bbd8f3c2b4df67dfe19652d29cc4c9c4b'),
}

def baseline(base):
    path,digest=BASELINES[base];data=(ROOT/path).read_bytes()
    assert len(data)==0x40000 and sha(data)==digest
    return data

def build():
    preflight();OUT.mkdir(parents=True,exist_ok=True)
    obj,elf,binary=[OUT/n for n in ('voice.o','UsbVoice.elf','UsbVoice.bin')]
    subprocess.run(['arm-none-eabi-gcc','-Os','-mcpu=arm7tdmi','-mthumb','-mthumb-interwork',
        '-fshort-wchar','-ffreestanding','-fno-builtin','-fno-common','-fno-unwind-tables','-fno-jump-tables',
        '-fno-asynchronous-unwind-tables','-Wall','-Wextra','-Werror','-fstack-usage',
        '-c',str(ROOT/'native/usb_voice.c'),'-o',str(obj)],check=True)
    subprocess.run(['arm-none-eabi-ld','--build-id=none','-T',str(ROOT/'native/usb_voice.ld'),'-o',str(elf),str(obj)],check=True)
    subprocess.run(['arm-none-eabi-objcopy','-O','binary','--only-section=.text',str(elf),str(binary)],check=True)
    names={n:int(a,16) for a,t,n in (line.split() for line in subprocess.check_output(['arm-none-eabi-nm',str(elf)],text=True).splitlines())}
    code=binary.read_bytes();assert names['conversation_entry']==BASE and BASE+len(code)<=0x45680000
    current=baseline(0x45640000);off=BASE-0x45640000
    previous=(ROOT/'releases/usb-voice-v1/build/usb-voice/UsbVoice.bin').read_bytes()
    assert sha(previous)=='e1f0cb1fe754cfdbd1ddda4d134238887d294fe2d3a2fac9e28499dddf8990cf'
    assert current[off:off+len(previous)]==previous
    assert current[off+len(previous):off+max(len(previous),len(code))]==b'\xff'*max(0,len(code)-len(previous))
    changes=[(BASE,current[off:off+len(code)],code),
        (MENU_TABLE,bytes.fromhex('34ed674501d86745'),struct.pack('<II',names['conversation_menu_id'],BASE|1)),
        (TABLE,bytes.fromhex('48ed6745b1d8674500000000'),struct.pack('<III',names['codex_at_name'],names['codex_at_entry']|1,0))]
    for base in BASELINES:
        data=bytearray(baseline(base))
        for address,old,new in changes:
            if base<=address<base+len(data):
                at=address-base;assert data[at:at+len(old)]==old;data[at:at+len(new)]=new
        (OUT/f'sector-{base:08x}.bin').write_bytes(data)
    oldmenu=(ROOT/'releases/usb-voice-v1/build/usb-voice/menu.usb-voice.ml').read_bytes()
    assert sha(oldmenu)=='764700bf4f43936b2d97520aa8dcd268ccbc1c6b3b86e90ff00c265461924f46'
    menu=oldmenu
    (OUT/'menu.usb-voice.ml').write_bytes(menu)
    report={'code_sha256':sha(code),'code_bytes':len(code),'symbols':names,'base':BASE,
        'table_new':changes[2][2].hex(),'menu_table_new':changes[1][2].hex(),
        'menu_sha256':sha(menu),'old_menu_sha256':sha(oldmenu),'hardware_verified':False,
        'changes':[{'address':a,'old_sha256':sha(old),'new_sha256':sha(new),'bytes':len(new)} for a,old,new in changes],
        'sectors':{f'{b:08x}':sha((OUT/f'sector-{b:08x}.bin').read_bytes()) for b in BASELINES}}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n')
    print({k:v for k,v in report.items() if k not in ('symbols','changes')})
if __name__=='__main__':build()

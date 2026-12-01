"""Build a stateless AT transport probe; never opens USB or changes firmware."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
from se_mod import preflight
from verify_main import MAIN, blocks

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/at-channel'
BASE=0x4567c300
TABLE=0x443c4fc4
REGISTRY=0x443c4f1c
COUNT=279
MAIN_BASE=0x44140000
CURRENT=ROOT/'backups/w300-20261117T181513Z/native-patched-45640000.bin'

def sha(b):return hashlib.sha256(b).hexdigest()

def build():
    preflight();OUT.mkdir(parents=True,exist_ok=True)
    main=(ROOT/'build/main.raw').read_bytes()
    records=blocks(MAIN.read_bytes())
    assert all(a==MAIN_BASE+i*65536 for i,(a,_,_) in enumerate(records))
    assert main==b''.join(d for _,d,_ in records), 'Disassembly image differs from pinned MAIN'
    obj,elf,binary=[OUT/n for n in ('probe.o','AtChannel.elf','AtChannel.bin')]
    subprocess.run(['arm-none-eabi-gcc','-Os','-mcpu=arm7tdmi','-mthumb',
        '-mthumb-interwork','-ffreestanding','-fno-builtin','-fno-common',
        '-fno-unwind-tables','-fno-asynchronous-unwind-tables','-Wall','-Wextra','-Werror',
        '-fstack-usage','-c',str(ROOT/'native/at_channel_probe.c'),'-o',str(obj)],check=True)
    subprocess.run(['arm-none-eabi-ld','--build-id=none','-T',str(ROOT/'native/at_channel_probe.ld'),
        '-o',str(elf),str(obj)],check=True)
    subprocess.run(['arm-none-eabi-objcopy','-O','binary','--only-section=.text',str(elf),str(binary)],check=True)
    names={n:int(a,16) for a,t,n in (line.split() for line in
        subprocess.check_output(['arm-none-eabi-nm',str(elf)],text=True).splitlines())}
    code=binary.read_bytes();assert names['codex_at_entry']==BASE and len(code)<=2048
    current=CURRENT.read_bytes();off=BASE-0x45640000
    assert current[off:off+len(code)]==b'\xff'*len(code)
    old=main[TABLE-MAIN_BASE:TABLE-MAIN_BASE+12]
    p,handler,flags=struct.unpack('<III',old)
    assert main[p-MAIN_BASE:p-MAIN_BASE+9]==b'*BINARY?\0'
    assert (handler,flags)==(0x44924c39,1) # stock always returns unsupported
    new=struct.pack('<III',names['codex_at_name'],BASE|1,0)
    registry=bytearray(main[REGISTRY-MAIN_BASE:REGISTRY-MAIN_BASE+COUNT*12])
    registry[TABLE-REGISTRY:TABLE-REGISTRY+12]=new
    labels=[]
    for i in range(COUNT):
        p=struct.unpack_from('<I',registry,i*12)[0]
        source,at=(code,p-BASE) if BASE<=p<BASE+len(code) else (main,p-MAIN_BASE)
        labels.append(source[at:at+100].split(b'\0',1)[0])
    assert labels==sorted(labels) and len(set(labels))==COUNT
    result={'status':'built_not_installed','version':1,'base':BASE,'entry':BASE|1,
        'code_bytes':len(code),'code_sha256':sha(code),'table':TABLE,'table_old':old.hex(),
        'table_new':new.hex(),'symbols':names,'baseline_code_sha256':sha(current),
        'registry_count':COUNT,'registry_order_and_indices_preserved':True,
        'replaced_unsupported_command':'AT*BINARY?','new_command':'AT*ECODEX=',
        'opens_files':False,'records_audio':False,'uses_obex':False,'uses_gui':False,
        'hardware_verified':False}
    (OUT/'plan.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='symbols'},indent=2))

if __name__=='__main__':build()

"""Build isolated resident v4 Bluetooth worker candidate over exact installed v3.

Never modifies build/ram-loader or starts USB. Tail expansion is permitted
only over the FF-filled suffix of the saved v3 sector. Produces rollback pins.
"""
import json
import struct
from build_ram_loader import ROOT,BASE,TABLE,MENU_TABLE,FLAGS,run,sha,symbols,package
OUT=ROOT/'build/bt-owner-loader-v4'
OLD=ROOT/'releases/ram-loader-v3/build/ram-loader'
PINS={0x45640000:'bb0f53188416f353924f39d4f403acf1e8c2c652fb0954143ff02779b7d486c3',
      0x44540000:'1d0454c54945b83998158d13128b864768cdd77aa76080ccec31a4ec8b247514',
      0x443c0000:'d9d06c70f9f35d9c5a9606075009542c4def0a28bacc72eb1b7efa3b308ad15b'}

def baseline(base):
    b=(OLD/f'sector-{base:08x}.bin').read_bytes()
    assert len(b)==0x40000 and sha(b)==PINS[base]
    return b

def build():
    OUT.mkdir(exist_ok=True)
    objects=[]
    for stem in ('loader','bt_owner','bt_service','bt_native'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,'-DCODEX_BT_OWNER','-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    for stem in ('cpu','bt_owner_entry'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram'/(stem+'.S')),'-o',str(obj))
    elf=OUT/'RamLoader.elf'
    run('arm-none-eabi-ld','--build-id=none','-T',str(ROOT/'native/ram/loader.ld'),'-o',str(elf),*objects)
    run('arm-none-eabi-objcopy','-O','binary','--only-section=.text',str(elf),str(OUT/'RamLoader.bin'))
    code=(OUT/'RamLoader.bin').read_bytes();names=symbols(elf)
    prior=(OLD/'RamLoader.bin').read_bytes()
    assert sha(prior)=='a30ca37e2c7f30e5cca30a4edf054348f4701f7c2bcab275ea39d95a925886bf'
    source=baseline(0x45640000);off=BASE-0x45640000
    assert source[off:off+len(prior)]==prior
    assert BASE+len(code)<=0x45680000
    assert source[off+5545:]==b'\xff'*len(source[off+5545:])
    # Existing owned code extent is 5545 bytes; additional bytes are all FF.
    changes={0x45640000:(BASE,code),
      0x44540000:(MENU_TABLE,struct.pack('<II',names['conversation_menu_id'],BASE|1)),
      0x443c0000:(TABLE,struct.pack('<III',names['codex_at_name'],names['codex_at_entry']|1,0))}
    sectors={}
    for base,(address,data) in changes.items():
        b=bytearray(baseline(base));at=address-base;b[at:at+len(data)]=data
        (OUT/f'sector-{base:08x}.bin').write_bytes(b);sectors[f'{base:08x}']=sha(b)
    run('arm-none-eabi-gcc',*FLAGS,'-DCODEX_BT_OWNER','-c',str(ROOT/'native/ram/bt_owner_probe.c'),'-o',str(OUT/'probe.o'))
    probe=OUT/'probe.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(probe),str(OUT/'probe.o'))
    blob,meta=package(probe,107,32);(OUT/'probe.ram').write_bytes(blob)
    report=dict(code_bytes=len(code),code_sha256=sha(code),symbols=names,
      table_new=changes[0x443c0000][1].hex(),sectors=sectors,baseline_pins={hex(k):v for k,v in PINS.items()},
      probe={**meta,'sha256':sha(blob)},resident_API=3,transport_version=3,
      boot_flash_changes=False,installed=False,hardware_verified=False,
      purpose='Owned OSE event reception and ephemeral RFCOMM register/remove only; no audio')
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n')
    print({k:v for k,v in report.items() if k not in ('symbols','probe')})
    return report

if __name__=='__main__':build()

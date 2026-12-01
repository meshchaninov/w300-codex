"""Build a RAM-resident worker and its detachable launcher. No flash/USB.

The worker image is relocated into its own boot-lifetime allocation before
creating an OSE process. Upload module banks may then be replaced safely.
"""
import json,zlib,struct
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/bt-rom-capsule-v6'
def build(variant=6):
    if variant not in (6,7,8):raise ValueError('Unknown ROM reader variant')
    out=ROOT/f'build/bt-rom-capsule-v{variant}'
    return build_into(out,variant)
def build_into(OUT,variant):
    defines=['-DCODEX_BT_ROM_CLOCK_DIAGNOSTICS=1'] if variant>=7 else []
    if variant==8:defines.append('-DCODEX_BT_ROM_BOARD_DIAGNOSTICS=1')
    tag={6:144,7:202,8:203}[variant]
    OUT.mkdir(exist_ok=True);objects=[]
    for stem in ('bt_rom_owner',):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,*defines,'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    obj=OUT/'worker_entry.o';objects.append(str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/bt_radio_entry.S'),'-o',str(obj))
    elf=OUT/'worker.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','bt_radio_probe','-o',str(elf),*objects)
    payload,meta=package(elf,tag,0);names=symbols(elf)
    (OUT/'worker.payload').write_bytes(payload)
    header=['#define CAPSULE_CRC '+str(zlib.crc32(payload))+'u',
            '#define CAPSULE_IMAGE_SIZE '+str(meta['image_bytes'])+'u',
            '#define CAPSULE_RELOCS '+str(len(meta['relocations']))+'u']
    for macro,name in (('PROBE','bt_radio_probe'),('SNAPSHOT','bt_radio_snapshot'),('CANCEL','bt_radio_cancel')):
        header.append('#define CAPSULE_'+macro+' '+str(names[name]|1)+'u')
    header.append('static const u8 capsule_payload[]={'+','.join(map(str,payload))+'};')
    (OUT/'capsule_payload.h').write_text('\n'.join(header)+'\n')
    obj=OUT/'launcher.o';cpu=OUT/'cpu.o';outer=OUT/'launcher.elf'
    run('arm-none-eabi-gcc',*FLAGS,*defines,'-I',str(OUT),'-c',str(ROOT/'native/ram/bt_rom_capsule.c'),'-o',str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(cpu))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(outer),str(obj),str(cpu))
    blob,outer_meta=package(outer,tag,108);(OUT/'capsule.ram').write_bytes(blob)
    report={'worker':meta,'launcher':outer_meta,'launcher_sha256':sha(blob),'worker_sha256':sha(payload),
        'persistent_allocation_bytes_max':16+136+31+meta['image_bytes'],'OSE_stack_bytes':16384,
        'allocation_lifetime':'until handset reboot; one capsule per environment key',
        'flash_writes':False,'microphone':False,'SCO':False,'HFP':False,'hardware_verified':False}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())

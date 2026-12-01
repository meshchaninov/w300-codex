"""Build a RAM-resident worker and its detachable launcher. No flash/USB.

The worker image is relocated into its own boot-lifetime allocation before
creating an OSE process. Upload module banks may then be replaced safely.
"""
import json,zlib,struct
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/bt-dte-capsule-v1'
def build():
    OUT.mkdir(exist_ok=True);objects=[]
    for stem in ('bt_native','bt_service','bt_dte','bt_dte_owner'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    obj=OUT/'worker_entry.o';objects.append(str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/bt_dte_entry.S'),'-o',str(obj))
    elf=OUT/'worker.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','bt_dte_owner_probe','-o',str(elf),*objects)
    payload,meta=package(elf,117,0);names=symbols(elf)
    (OUT/'worker.payload').write_bytes(payload)
    header=['#define CAPSULE_CRC '+str(zlib.crc32(payload))+'u',
            '#define CAPSULE_IMAGE_SIZE '+str(meta['image_bytes'])+'u',
            '#define CAPSULE_RELOCS '+str(len(meta['relocations']))+'u']
    for macro,name in (('PROBE','bt_dte_owner_probe'),('SNAPSHOT','bt_dte_owner_snapshot'),('CANCEL','bt_dte_owner_cancel')):
        header.append('#define CAPSULE_'+macro+' '+str(names[name]|1)+'u')
    header.append('static const u8 capsule_payload[]={'+','.join(map(str,payload))+'};')
    (OUT/'capsule_payload.h').write_text('\n'.join(header)+'\n')
    obj=OUT/'launcher.o';cpu=OUT/'cpu.o';outer=OUT/'launcher.elf'
    run('arm-none-eabi-gcc',*FLAGS,'-I',str(OUT),'-c',str(ROOT/'native/ram/bt_dte_capsule.c'),'-o',str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(cpu))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(outer),str(obj),str(cpu))
    blob,outer_meta=package(outer,117,68);(OUT/'capsule.ram').write_bytes(blob)
    report={'worker':meta,'launcher':outer_meta,'launcher_sha256':sha(blob),'worker_sha256':sha(payload),
        'persistent_allocation_bytes_max':16+812+31+meta['image_bytes'],'OSE_stack_bytes':16384,
        'allocation_lifetime':'until handset reboot; one capsule per environment key',
        'flash_writes':False,'microphone':False,'SCO':False,'HFP':False,'hardware_verified':False}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())

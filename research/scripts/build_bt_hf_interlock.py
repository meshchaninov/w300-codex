"""Offline HFP16 worker with persistent DSP/route close barrier.

No launcher or uploadable .ram file: a persistent coordinator and immutable
provider descriptors are still required before any handset installation.
"""
import json,struct
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/bt-hf-interlock-offline'
FIELDS=('pid','busy','cancel','controller_pid','audio','audio_generation','bridge',
        'bridge_bound','bridge_close_requested','bridge_sco_stop','sco','hf','peer',
        'record','dte','guard')
def build():
    OUT.mkdir(exist_ok=True);objects=[]
    flags=['-DCODEX_HF_CLOSE_BARRIER','-DCODEX_DSP_PAUSE=10','-DCODEX_ROUTE_PCM_LINE']
    for stem in ('bt_native','bt_service','bt_dte','hfp_hf','bt_sdp','bt_hf_record',
                 'bt_peer','bt_sco_event','bt_sco_session','bt_incoming','bt_sco_guard',
                 'audio_path','dsp_bridge_status','audio_close_barrier','bt_hf_owner'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,*flags,'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    obj=OUT/'entry.o';objects.append(str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/bt_hf_entry.S'),'-o',str(obj))
    elf=OUT/'worker.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),
        '-e','bt_hf_owner_probe','-o',str(elf),*objects)
    blob,meta=package(elf,224,0)
    names=['offsetof(BtHfOwner,'+n+')' for n in FIELDS]+['sizeof(BtHfOwner)']
    (OUT/'offsets.c').write_text('#include "bt_hf_owner.h"\n#include <stddef.h>\nconst unsigned offsets[]={'+','.join(names)+'};\n')
    run('arm-none-eabi-gcc',*FLAGS,*flags,'-I',str(ROOT/'native/ram'),'-c',str(OUT/'offsets.c'),'-o',str(OUT/'offsets.o'))
    run('arm-none-eabi-objcopy','-O','binary','--only-section=.rodata',str(OUT/'offsets.o'),str(OUT/'offsets.bin'))
    values=struct.unpack('<'+str(len(names))+'I',(OUT/'offsets.bin').read_bytes())
    offsets=dict(zip(FIELDS+('size',),values))
    (OUT/'offsets.json').write_text(json.dumps(offsets,indent=2)+'\n')
    (OUT/'plan.json').write_text(json.dumps(dict(offline_only=True,hardware_tested=False,
        close_barrier_integrated=True,coordinator_integrated=False,provider_pointers_from_USB=False,
        image_bytes=meta['image_bytes'],sha256=sha(blob)),indent=2)+'\n')
    return blob,symbols(elf),offsets
if __name__=='__main__':
    blob,_,_=build();print(dict(offline_only=True,bytes=len(blob)))

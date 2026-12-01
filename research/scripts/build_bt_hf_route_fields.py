"""Read-only codec cache launcher, tag194; reuses frozen HFP15 worker.

No worker rebuild, new process, HCI write, flash or hardware access.
"""
import json,re
from build_ram_loader import ROOT,FLAGS,run,package,sha
OUT=ROOT/'build/bt-hf-route-fields-v2'
HF=ROOT/'build/bt-hf-capsule-v15'
def build(*,out=None,pcm_line=False):
    OUT=out or globals()['OUT']
    OUT.mkdir(exist_ok=True)
    route=ROOT/('build/route-capsule-v2' if pcm_line else 'build/route-capsule-v1')
    for directory in (HF,route):
        v=json.loads((directory/'verification.json').read_text())
        assert v['passed'] and v['launcher_sha256']==sha((directory/'capsule.ram').read_bytes())
    defines={k:int(v) for k,v in re.findall(r'#define CAPSULE_(\w+) (\d+)u',(route/'capsule_payload.h').read_text())}
    (OUT/'route_descriptor.h').write_text('\n'.join(f'#define ROUTE_{k} {defines[k]}u' for k in ('CRC','IMAGE_SIZE','PROBE','SNAPSHOT','CANCEL'))+'\n')
    (OUT/'capsule_payload.h').write_bytes((HF/'capsule_payload.h').read_bytes())
    obj=OUT/'launcher.o';cpu=OUT/'cpu.o';elf=OUT/'launcher.elf'
    extra=['-DCODEX_ROUTE_PCM_LINE'] if pcm_line else []
    run('arm-none-eabi-gcc',*FLAGS,*extra,'-DCODEX_ROUTE_BRIDGE','-DCODEX_CODEC_CACHE','-DCODEX_CODEC_STATE','-I',str(OUT),'-c',str(ROOT/'native/ram/bt_hf_capsule.c'),'-o',str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(cpu))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj),str(cpu))
    blob,meta=package(elf,208 if pcm_line else 194,124);(OUT/'capsule.ram').write_bytes(blob)
    report={'launcher':meta,'launcher_sha256':sha(blob),'worker_sha256':sha((HF/'worker.payload').read_bytes()),
      'flash_writes':False,'PCM_changes':False,'new_worker_allocations':False,
      'route_descriptor':defines,'route_fields_native_AUC':True,'codec_cache_read_only':True,'codec_cache_bytes':768,'hardware_verified':False}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())

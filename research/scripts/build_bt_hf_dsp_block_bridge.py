"""Alternate launcher, tag161; reuses frozen HFP15 and DSP block workers.

No worker rebuild, flash or hardware access during build. HFP owner may be
created after reboot; the DSP block worker must already exist.
"""
import json,re
from build_ram_loader import ROOT,FLAGS,run,package,sha
OUT=ROOT/'build/bt-hf-dsp-block-bridge-v1'
HF=ROOT/'build/bt-hf-capsule-v15'
PCM=ROOT/'build/dsp-block-reader-v1'
def build():
    OUT.mkdir(exist_ok=True)
    for directory in (HF,PCM):
        v=json.loads((directory/'verification.json').read_text())
        assert v['passed'] and v['launcher_sha256']==sha((directory/'capsule.ram').read_bytes())
    header=(PCM/'capsule_payload.h').read_text()
    defines={k:int(v) for k,v in re.findall(r'#define CAPSULE_(\w+) (\d+)u',header)}
    (OUT/'pcm_descriptor.h').write_text('\n'.join(f'#define PCM_{k} {defines[k]}u' for k in ('CRC','IMAGE_SIZE','PROBE','SNAPSHOT','CANCEL','COPY'))+'\n')
    (OUT/'capsule_payload.h').write_bytes((HF/'capsule_payload.h').read_bytes())
    obj=OUT/'launcher.o';cpu=OUT/'cpu.o';elf=OUT/'launcher.elf'
    run('arm-none-eabi-gcc',*FLAGS,'-DCODEX_DSP_BRIDGE','-DCODEX_DSP_BLOCK=1','-I',str(OUT),'-c',str(ROOT/'native/ram/bt_hf_capsule.c'),'-o',str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(cpu))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj),str(cpu))
    blob,meta=package(elf,161,124);(OUT/'capsule.ram').write_bytes(blob)
    report={'launcher':meta,'launcher_sha256':sha(blob),'worker_sha256':sha((HF/'worker.payload').read_bytes()),
      'dsp_worker_sha256':sha((PCM/'worker.payload').read_bytes()),'pcm_descriptor':defines,
      'flash_writes':False,'PCM_changes':False,'new_DSP_worker_allocations':False,
      'requires_existing_dsp_worker':True,'hardware_verified':False}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())

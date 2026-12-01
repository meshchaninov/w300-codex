"""Read-only codec cache launcher, tag187; reuses frozen HFP15 worker.

No worker rebuild, new process, HCI write, flash or hardware access.
"""
import json,re
from build_ram_loader import ROOT,FLAGS,run,package,sha
OUT=ROOT/'build/bt-hf-codec-state-v1'
HF=ROOT/'build/bt-hf-capsule-v15'
def build():
    OUT.mkdir(exist_ok=True)
    for directory in (HF,):
        v=json.loads((directory/'verification.json').read_text())
        assert v['passed'] and v['launcher_sha256']==sha((directory/'capsule.ram').read_bytes())
    (OUT/'capsule_payload.h').write_bytes((HF/'capsule_payload.h').read_bytes())
    obj=OUT/'launcher.o';cpu=OUT/'cpu.o';elf=OUT/'launcher.elf'
    run('arm-none-eabi-gcc',*FLAGS,'-DCODEX_CODEC_CACHE','-DCODEX_CODEC_STATE','-I',str(OUT),'-c',str(ROOT/'native/ram/bt_hf_capsule.c'),'-o',str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(cpu))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj),str(cpu))
    blob,meta=package(elf,187,124);(OUT/'capsule.ram').write_bytes(blob)
    report={'launcher':meta,'launcher_sha256':sha(blob),'worker_sha256':sha((HF/'worker.payload').read_bytes()),
      'flash_writes':False,'PCM_changes':False,'new_worker_allocations':False,
      'codec_cache_read_only':True,'codec_cache_bytes':768,'hardware_verified':False}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())

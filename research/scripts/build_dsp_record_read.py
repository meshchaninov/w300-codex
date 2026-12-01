"""Bounded recording diagnostic, reusing verified DSP6; no worker rebuild."""
import json,re
from build_ram_loader import ROOT,FLAGS,run,package,sha
OUT=ROOT/'build/dsp-record-read-v1'
DSP=ROOT/'build/dsp-read-capsule-v6'
TAG=159
def build():
 OUT.mkdir(exist_ok=True)
 v=json.loads((DSP/'verification.json').read_text())
 assert v['passed'] and v['launcher_sha256']==sha((DSP/'capsule.ram').read_bytes())
 defs={k:int(v) for k,v in re.findall(r'#define CAPSULE_(\w+) (\d+)u',(DSP/'capsule_payload.h').read_text())}
 (OUT/'dsp_descriptor.h').write_text('\n'.join(f'#define DSP_{k} {defs[k]}u' for k in ('CRC','IMAGE_SIZE','PROBE','SNAPSHOT','CANCEL'))+'\n')
 obj=OUT/'probe.o';elf=OUT/'probe.elf'
 run('arm-none-eabi-gcc',*FLAGS,'-I',str(OUT),'-c',str(ROOT/'native/ram/dsp_record_read.c'),'-o',str(obj))
 run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
 blob,meta=package(elf,TAG,4096);(OUT/'probe.ram').write_bytes(blob)
 result={**meta,'sha256':sha(blob),'descriptor':defs,'new_workers':False,'microphone':True,'hardware_executed':False}
 (OUT/'plan.json').write_text(json.dumps(result,indent=2)+'\n');return result
if __name__=='__main__':print(build())

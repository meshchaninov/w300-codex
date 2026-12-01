"""Tag188 fixed read-only native acoustic profile cache, no new OSE worker."""
import json
from build_ram_loader import ROOT,FLAGS,run,package,sha
OUT=ROOT/'build/profile-cache-v1'
def build():
    OUT.mkdir(exist_ok=True)
    obj=OUT/'module.o';elf=OUT/'module.elf'
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/profile_cache.c'),'-o',str(obj))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
    blob,meta=package(elf,188,4);(OUT/'module.ram').write_bytes(blob)
    report={**meta,'sha256':sha(blob),'flash_writes':False,'audio_writes':False,'hardware_verified':False}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())

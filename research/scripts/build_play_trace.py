"""Build an isolated playback-only RAM diagnostic, tag110."""
import json
from build_ram_loader import ROOT,FLAGS,run,package,sha
OUT=ROOT/'build/play-trace-candidate'
def build():
    OUT.mkdir(exist_ok=True)
    obj=OUT/'trace.o';elf=OUT/'trace.elf'
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/play_trace.c'),'-o',str(obj))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(elf),str(obj))
    blob,meta=package(elf,110,4096)
    (OUT/'trace.ram').write_bytes(blob)
    report={**meta,'sha256':sha(blob),'package_bytes':len(blob),'microphone_used':False,'SCO_enabled':False}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n')
    return report
if __name__=='__main__':print(build())

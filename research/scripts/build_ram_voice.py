"""Build the voice RAM module using the resident package format."""
from build_ram_loader import ROOT,OUT,FLAGS,run,package

def build():
    run('arm-none-eabi-gcc',*FLAGS,'-c',str(ROOT/'native/ram/voice.c'),'-o',str(OUT/'voice.o'))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(OUT/'voice.elf'),str(OUT/'voice.o'))
    data,metadata=package(OUT/'voice.elf',100,4096)
    (OUT/'voice.ram').write_bytes(data)
    print('Built voice.ram:',len(data),'bytes')
if __name__=='__main__':build()

"""Build a transport-only diagnostic; leaves the voice module unchanged."""
from build_ram_loader import ROOT, OUT, FLAGS, run, package

if __name__ == '__main__':
    run('arm-none-eabi-gcc', *FLAGS, '-c', str(ROOT/'native/ram/link_benchmark.c'), '-o', str(OUT/'link-benchmark.o'))
    run('arm-none-eabi-ld', '--emit-relocs', '-T', str(ROOT/'native/ram/module.ld'), '-o', str(OUT/'link-benchmark.elf'), str(OUT/'link-benchmark.o'))
    data, metadata = package(OUT/'link-benchmark.elf', 101, 4)
    (OUT/'link-benchmark.ram').write_bytes(data)
    print(metadata)

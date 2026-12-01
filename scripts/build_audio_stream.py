"""Build a standalone CoreAudio pipe helper; never rebuild Bluetooth TCC app."""
import subprocess,json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'build/bluetooth'
def build():
    OUT.mkdir(parents=True,exist_ok=True);obj=OUT/'audio_ring.o';binary=OUT/'w300-audio-stream'
    subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O2','-c',str(ROOT/'native/mac/audio_ring.c'),'-o',str(obj)],check=True)
    cache=OUT/'module-cache';cache.mkdir(exist_ok=True)
    subprocess.run(['swiftc','-O','-module-cache-path',str(cache),'-import-objc-header',str(ROOT/'native/mac/audio_ring.h'),str(ROOT/'scripts/w300_audio_stream.swift'),str(obj),'-framework','CoreAudio','-o',str(binary)],check=True)
    subprocess.run([str(binary),'--self-test'],check=True)
    report=dict(binary=str(binary),sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),hardware_tested=False,changes_default_devices=False,changes_input_volume=False,output_volume_change='paired W300 only, explicit --device-output-volume')
    (OUT/'audio-stream-build.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())

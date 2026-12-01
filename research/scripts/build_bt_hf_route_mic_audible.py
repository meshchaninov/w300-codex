"""Tag205 bridge reusing HFP15/route1 and separately installed p15 worker."""
from build_bt_hf_route_mic_long import build as base_build, ROOT, HF
OUT=ROOT/'build/bt-hf-route-mic-audible-v1'
PCM=ROOT/'build/dsp-pcm-mic-audible-v1'
TAG=205
def build():return base_build(out=OUT,pcm=PCM,tag=TAG,audible=True)
if __name__=='__main__':print(build())

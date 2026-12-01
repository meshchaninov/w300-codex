"""Tag207: isolated route2 + existing one-shot p15; frozen HFP15 worker."""
from build_ram_loader import ROOT
from build_bt_hf_route_mic_long import build as base_build,HF
OUT=ROOT/'build/bt-hf-route-pcm-line-v1'
def build():
    return base_build(out=OUT,pcm=ROOT/'build/dsp-pcm-mic-audible-v1',tag=207,audible=True,pcm_line=True)
if __name__=='__main__':print(build())

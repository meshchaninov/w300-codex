"""Tag212 route2+p17, frozen HFP worker. No controller parameter changes."""
from build_ram_loader import ROOT
from build_bt_hf_route_mic_long import build as base_build,HF
OUT=ROOT/'build/bt-hf-route-mic-speaking-v1'
def build():
    return base_build(out=OUT,pcm=ROOT/'build/dsp-pcm-mic-speaking-v1',tag=212,
                      audible=True,pcm_line=True,mic_input=True,mic_speaking=True)
if __name__=='__main__':print(build())

"""Tag210 route2+p16, frozen HFP worker. No controller parameter changes."""
from build_ram_loader import ROOT
from build_bt_hf_route_mic_long import build as base_build,HF
OUT=ROOT/'build/bt-hf-route-mic-input-v1'
def build():
    return base_build(out=OUT,pcm=ROOT/'build/dsp-pcm-mic-input-v1',tag=210,
                      audible=True,pcm_line=True,mic_input=True)
if __name__=='__main__':print(build())

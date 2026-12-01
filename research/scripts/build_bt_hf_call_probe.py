"""Tag217: p19 bounded call probe with ordered stop and frozen HFP/route."""
from build_ram_loader import ROOT
from build_bt_hf_route_mic_long import build as base_build
OUT=ROOT/'build/bt-hf-call-probe-v1'
def build():
    return base_build(out=OUT,pcm=ROOT/'build/dsp-pcm-call-probe-v1',tag=217,
        audible=True,pcm_line=True,mic_input=True,mic_speaking=True,
        mic_cancel=True,ordered_stop=True,mic_call_probe=True)
if __name__=='__main__':print(build())

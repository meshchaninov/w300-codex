"""Tag222: p20 bounded call and visible pre-call countdown. No new HFP worker."""
from build_ram_loader import ROOT
from build_bt_hf_route_mic_long import build as base_build
OUT=ROOT/'build/bt-hf-call-repeat-v1'
def build():
    return base_build(out=OUT,pcm=ROOT/'build/dsp-pcm-call-repeat-v1',tag=222,
        audible=True,pcm_line=True,mic_input=True,mic_speaking=True,
        mic_cancel=True,ordered_stop=True,mic_call_probe=True,mic_call_guard=True,
        call_repeat=True)
if __name__=='__main__':print(build())

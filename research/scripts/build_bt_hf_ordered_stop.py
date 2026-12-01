"""Tag213: ordered asynchronous GUI stop, frozen p17/route2/HFP15 workers.

This build tests cancellation only; it must never restart consumed p17.
"""
from build_ram_loader import ROOT
from build_bt_hf_route_mic_long import build as base_build,HF
OUT=ROOT/'build/bt-hf-ordered-stop-v1'
def build():
    return base_build(out=OUT,pcm=ROOT/'build/dsp-pcm-mic-speaking-v1',tag=213,
                      audible=True,pcm_line=True,mic_input=True,mic_speaking=True,
                      ordered_stop=True)
if __name__=='__main__':print(build())

"""Tag215: ordered asynchronous GUI stop, frozen p18/route2/HFP15 workers.

This build tests cancellable active audio with verified ordered shutdown.
"""
from build_ram_loader import ROOT
from build_bt_hf_route_mic_long import build as base_build,HF
OUT=ROOT/'build/bt-hf-mic-cancel-v1'
def build():
    return base_build(out=OUT,pcm=ROOT/'build/dsp-pcm-mic-cancel-v1',tag=215,
                      audible=True,pcm_line=True,mic_input=True,mic_speaking=True,mic_cancel=True,
                      ordered_stop=True)
if __name__=='__main__':print(build())

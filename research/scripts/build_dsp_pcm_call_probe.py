"""p19: 15-second cancellable audio lease, identical DSP code and rollback."""
from build_auc_dispatch_capsule import build as base_build,ROOT
from build_dsp_pcm_mic_tail import main as image_build
OUT=ROOT/'build/dsp-pcm-call-probe-v1'
TAG=216
def build():
    image_build()
    return base_build(out=OUT,tag=TAG,dsp_read=13,dsp_pause=10,codec_window=True,
        mic_tail=True,mic_long=True,mic_audible=True,mic_input=True,
        mic_speaking=True,mic_cancel=True,mic_call_probe=True)
if __name__=='__main__':print(build())

"""One-shot two-second physical audio probe; exact p14 DSP code, new owner."""
from build_auc_dispatch_capsule import build as base_build, ROOT
from build_dsp_pcm_mic_tail import main as image_build
OUT=ROOT/'build/dsp-pcm-mic-audible-v1'
TAG=204
def build():
 image_build()
 return base_build(out=OUT,tag=TAG,dsp_read=13,dsp_pause=10,codec_window=True,
                   mic_tail=True,mic_long=True,mic_audible=True)
if __name__=='__main__':print(build())

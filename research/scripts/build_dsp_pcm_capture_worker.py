"""One-shot second PCM slot probe with executable and I/O rollback."""
from build_auc_dispatch_capsule import build as base_build,ROOT
from build_dsp_pcm_capture import main as image_build
OUT=ROOT/'build/dsp-pcm-capture-v1'
TAG=176
def build():
 image_build()
 return base_build(out=OUT,tag=TAG,dsp_read=13,dsp_pause=7)
if __name__=='__main__':print(build())

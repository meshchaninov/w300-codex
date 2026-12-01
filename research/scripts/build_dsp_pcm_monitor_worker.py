"""Fixed temporary mono IRQ monitor; no flash. Separate one-shot RAM owner."""
from build_auc_dispatch_capsule import build as base_build,ROOT
from build_dsp_pcm_monitor import main as image_build
OUT=ROOT/'build/dsp-pcm-monitor-v1'
TAG=170
def build():
 image_build()
 return base_build(out=OUT,tag=TAG,dsp_read=12,dsp_pause=4)
if __name__=='__main__':print(build())

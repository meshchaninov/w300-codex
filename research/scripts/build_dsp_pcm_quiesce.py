"""One source+sink pause/resume with live code and stopped-counter checks."""
from build_auc_dispatch_capsule import build as base_build,ROOT
OUT=ROOT/'build/dsp-pcm-pause-v2'
TAG=166
def build():return base_build(out=OUT,tag=TAG,dsp_read=10,dsp_pause=2)
if __name__=='__main__':print(build())

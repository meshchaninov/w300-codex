"""One source stop/resume inside native AUC; no full-PCM stop or code writes."""
from build_auc_dispatch_capsule import build as base_build,ROOT
OUT=ROOT/'build/dsp-pcm-pause-v1'
TAG=164
def build():return base_build(out=OUT,tag=TAG,dsp_read=9,dsp_pause=True)
if __name__=='__main__':print(build())

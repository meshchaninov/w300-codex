"""Pause PCM, change one diagnostic-name letter, verify and restore it."""
from build_auc_dispatch_capsule import build as base_build,ROOT
OUT=ROOT/'build/dsp-name-marker-v1'
TAG=168
def build():return base_build(out=OUT,tag=TAG,dsp_read=11,dsp_pause=3)
if __name__=='__main__':print(build())

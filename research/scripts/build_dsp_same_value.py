"""Build fixed same-value probe, no hardware access. Separate key and tag."""
from build_auc_dispatch_capsule import build as base_build,ROOT
OUT=ROOT/'build/dsp-same-value-v1'
TAG=162
def build():return base_build(out=OUT,tag=TAG,dsp_read=8,dsp_same_value=True)
if __name__=='__main__':print(build())

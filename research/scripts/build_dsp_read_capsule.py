from build_auc_dispatch_capsule import build as base_build,ROOT
OUT=ROOT/'build/dsp-read-capsule-v6'
TAG=157
def build():return base_build(out=OUT,tag=TAG,dsp_read=6)
if __name__=='__main__':print(build())

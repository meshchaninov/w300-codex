from build_auc_dispatch_capsule import build as base_build,ROOT
OUT=ROOT/'build/dsp-block-reader-v1'
TAG=160
def build():return base_build(out=OUT,tag=TAG,dsp_read=7,dsp_block=True)
if __name__=='__main__':print(build())

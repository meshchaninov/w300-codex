"""One-shot codec/BT PCM crossbridge with executable and I/O rollback."""
from build_auc_dispatch_capsule import build as base_build,ROOT
from build_dsp_pcm_crossbridge_trace import main as image_build
OUT=ROOT/'build/dsp-pcm-trace-v1'
TAG=196
def build():
 image_build()
 return base_build(out=OUT,tag=TAG,dsp_read=13,dsp_pause=10,codec_window=True,sample_trace=True)
if __name__=='__main__':print(build())

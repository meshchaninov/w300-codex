"""Tag208: route2 + complete fixed codec RAM cache, without DSP bridge commands."""
from build_ram_loader import ROOT
from build_bt_hf_route_fields import build as base_build,HF
OUT=ROOT/'build/bt-hf-route-pcm-cache-v1'
def build():return base_build(out=OUT,pcm_line=True)
if __name__=='__main__':print(build())

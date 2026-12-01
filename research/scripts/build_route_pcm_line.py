"""Isolated route owner v2: native field51, staged teardown; no hardware access."""
from build_ram_loader import ROOT
from build_route_capsule import build as base_build
OUT=ROOT/'build/route-capsule-v2'
def build():
    return base_build(out=OUT,pcm_line=True)
if __name__=='__main__':print(build())

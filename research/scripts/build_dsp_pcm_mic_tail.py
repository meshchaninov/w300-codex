"""Offline minimal trace: original p11 loop bytes, one store after RX batch.

Not installable as a worker yet. Requires new hash masking limited to DE/E0;
E2/E4 now hold executable helper instructions and must not be normalized.
"""
from build_dsp_pcm_crossbridge import main as base_main,model,ROOT,DATA,STATE
OUT=ROOT/'build/dsp-pcm-mic-tail-candidate'
def main():return base_main(mic_tail=True)
if __name__=='__main__':main()

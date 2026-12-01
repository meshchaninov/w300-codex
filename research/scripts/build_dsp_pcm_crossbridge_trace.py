"""Same bounded bridge with two data stores; no new I/O or timing delay.

Relies on stock AR3=4003 at both mono loop entries, freeing the two redundant
port-address loads. Does not modify native batch counts, ACKs or pointers.
"""
from build_dsp_pcm_crossbridge import main as base_main, model, ROOT, DATA, STATE
OUT=ROOT/'build/dsp-pcm-crossbridge-trace-candidate'
def main():return base_main(trace_samples=True)
if __name__=='__main__':main()

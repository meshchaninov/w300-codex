"""Rolling four-sample BT RX window; fixed40ms ARM stop/rollback transaction."""
from build_dsp_pcm_capture import main as build, model, DATA, ROOT
OUT = ROOT / 'build/dsp-pcm-rolling-candidate'
def main():
    return build(rolling=True)
if __name__ == '__main__':
    main()

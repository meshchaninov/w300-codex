"""Check a known523Hz quiet stimulus in a saved8kHz SCO capture.

A positive result proves a digital return path, not microphone/earpiece audio.
"""
import argparse,hashlib,json
from pathlib import Path
import numpy as np
RATE=8000;FREQ=523;WINDOW=160;STEP=8

def analyze(samples):
 x=np.asarray(samples,dtype=np.float64)
 if x.ndim!=1 or len(x)<WINDOW or not np.isfinite(x).all():
  return {'tone_detected':False,'reason':'invalid or insufficient samples'}
 windows=np.lib.stride_tricks.sliding_window_view(x,WINDOW)[::STEP]
 t=np.arange(WINDOW)/RATE
 basis=np.column_stack((np.ones(WINDOW),np.sin(2*np.pi*FREQ*t),np.cos(2*np.pi*FREQ*t)))
 q,_=np.linalg.qr(basis);centered=windows-windows.mean(axis=1,keepdims=True)
 energy=np.sum(centered**2,axis=1);fit=np.sum((centered@q[:,1:])**2,axis=1)
 ratio=np.divide(fit,energy,out=np.zeros_like(fit),where=energy>1e-20)
 rms=np.sqrt(energy/WINDOW)
 hits=(ratio>=.8)&(rms>=.0001)&(rms<=.1)
 longest=run=0;best_end=0
 for i,hit in enumerate(hits):
  run=run+1 if hit else 0
  if run>longest:longest=run;best_end=i
 best=int(np.argmax(np.where(rms>=.0001,ratio,-1)))
 return {'tone_detected':bool(longest>=3),'frequency_hz':FREQ,'sample_rate':RATE,
  'samples':len(x),'window_samples':WINDOW,'window_step':STEP,'longest_matching_windows':longest,
  'matching_start_seconds':(best_end-longest+1)*STEP/RATE if longest else None,
  'matching_duration_seconds':(WINDOW+(longest-1)*STEP)/RATE if longest else 0,
  'best_window_start_seconds':best*STEP/RATE,'best_tone_explained_energy':float(ratio[best]),
  'best_window_rms':float(rms[best]),'peak':float(np.max(np.abs(x))),
  'microphone_earpiece_verified':False}

def main():
 ap=argparse.ArgumentParser();ap.add_argument('report');a=ap.parse_args();p=Path(a.report)
 report=json.loads(p.read_text());f=Path(report['capture_file']);raw=f.read_bytes();assert len(raw)%4==0
 frames=[json.loads(line) for line in report['audio_output'].splitlines() if line.startswith('{')]
 final=next(row for row in frames if row.get('event')=='finished')
 assert final['input_saved'] and final['capture_file']==str(f) and final['continuous_tone']
 assert final['captured_samples']*4==len(raw) and not final['invalid_buffers'] and final['defaults_unchanged']
 assert report['audio_exit']==0 and report['dsp_pause']['original_code_restored'] and report['dsp_pause']['physical_slot_config_restored']
 result=analyze(np.frombuffer(raw,dtype='<f4'));result.update(capture_sha256=hashlib.sha256(raw).hexdigest(),report=str(p),capture_file=str(f))
 out=p.with_name(p.stem+'-loopback-analysis.json');out.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2));print(out)
if __name__=='__main__':main()

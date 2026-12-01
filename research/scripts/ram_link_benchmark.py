"""Bounded RAM RPC speed measurement. No audio capture, files on phone, or flash."""
import argparse
import json
import statistics
import struct
import time
from pathlib import Path
from ram_loader_host import RamPhone, RamSerial, OUT


def exchange(phone, sid, index):
    data=bytes((index+i)&255 for i in range(64))
    start=time.monotonic()
    size=phone.request(8,sid,64,*struct.unpack('>32H',data))
    response=phone.command(9,sid,phone.last_sequence)
    expected=bytes(data[i&63]^i for i in range(128))
    if size!=128 or response!='+ERAM:D,'+expected.hex():
        raise ValueError('Transport payload mismatch; benchmark stopped')
    return time.monotonic()-start


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',required=True)
    args=parser.parse_args()
    report={'status':'started','flash_writes':False,'audio_used':False,'obex_used':False}
    serial=None;phone=None;sid=None;started=False
    try:
        serial=RamSerial(args.port);phone=RamPhone(serial);phone.identify()
        if phone.version!=3:raise ValueError('Resident v3 required')
        state=phone.state()
        if not state or not state['open']:raise ValueError('Open Codex → USB conversation')
        sid=state['sid'];report['module']=phone.upload(sid,(OUT/'link-benchmark.ram').read_bytes())
        phone.request(5,sid);started=True
        durations=[];start=time.monotonic()
        while len(durations)<200 and time.monotonic()-start<20:
            durations.append(exchange(phone,sid,len(durations)))
        elapsed=time.monotonic()-start
        report.update(status='completed',exchanges=len(durations),elapsed_seconds=elapsed,
            median_ms=statistics.median(durations)*1000,p95_ms=sorted(durations)[int(.95*(len(durations)-1))]*1000,
            mac_to_phone_bytes_per_second=64*len(durations)/elapsed,
            phone_to_mac_bytes_per_second=128*len(durations)/elapsed)
    except BaseException as exc:
        report.update(status='failed',error=str(exc))
        raise
    finally:
        try:
            if started:phone.stop(sid)
        except Exception as exc:
            report.update(status='cleanup_failed',cleanup_error=str(exc))
            raise
        finally:
            if serial:serial.close()
            report['usb_released']=True
            path=Path(__file__).resolve().parents[1]/'reports/ram-link-benchmark.json'
            path.write_text(json.dumps(report,indent=2)+'\n')
            print(json.dumps(report,indent=2))

if __name__=='__main__':main()

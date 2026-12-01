"""One read-only cached-DSP snapshot while Bluetooth supervisor is paused.

No audio actions, module upload, stop, flash or reconnection. A bounded pause
of the parent status poll avoids concurrent requests on the resident queue;
the independent audio child and phone workers continue running.
"""
import argparse,json,os,re,signal,struct,subprocess
from pathlib import Path
from ram_loader_host import RamSerial,RamPhone,allowed
from conversation_ram_host import DSP_FIELDS,STATUS_FIELDS

class ReadOnlySerial(RamSerial):
    transaction_limit=100
    @staticmethod
    def command_allowed(command):
        if command in ('AT','AT+CGMI','AT+CGMR','AT*ECODEX=0','AT*ECODEX=1'):return True
        if not allowed(command):return False
        values=list(map(int,command.split('=')[1].split(',')))
        if values[0] in (7,9):return True
        return values[0]==8 and values[2]==1 and values[3] in (0,768) and not any(values[4:])

def read_snapshot(phone,sid,command,fields):
    size=phone.request(8,sid,1,command<<8,*([0]*31))
    reply=phone.command(9,sid,phone.last_sequence)
    if size!=4*len(fields) or not re.fullmatch(r'\+ERAM:D,[0-9a-fA-F]{'+str(size*2)+'}',reply):
        raise RuntimeError('Unexpected snapshot; do not retry')
    return dict(zip(fields,struct.unpack('<'+'I'*len(fields),bytes.fromhex(reply.split(',')[1]))))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('sid','owner','screen-bytes','supervisor-pid'):p.add_argument('--'+name,type=int,required=True)
    p.add_argument('--port',required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();report=dict(read_only=True,DSP_MMIO_read=False,flash_writes=False)
    supervisor=subprocess.check_output(['ps','-p',str(a.supervisor_pid),'-o','command='],text=True).strip()
    if not supervisor.endswith('scripts/probe_system_gateway_bluetooth.py --fresh-link --voice'):
        raise RuntimeError('Unexpected supervisor identity')
    port=None;paused=False
    try:
        os.kill(a.supervisor_pid,signal.SIGSTOP);paused=True
        port=ReadOnlySerial(a.port);phone=RamPhone(port);phone.identify()
        expected=dict(sid=a.sid,open=1,mode=2,tag=231,received=a.screen_bytes,total=a.screen_bytes,error=0)
        report['state_before']=phone.state()
        if report['state_before']!=expected:raise RuntimeError('Screen identity changed')
        report['status_before']=read_snapshot(phone,a.sid,0,STATUS_FIELDS)
        if report['status_before']['pid']!=a.owner:raise RuntimeError('Native owner changed')
        report['dsp']=read_snapshot(phone,a.sid,3,DSP_FIELDS)
        report['status_after']=read_snapshot(phone,a.sid,0,STATUS_FIELDS)
        report['state_after']=phone.state()
        if report['state_after']!=expected or report['status_after']['pid']!=a.owner:
            raise RuntimeError('Identity changed during cached read')
    except BaseException as exc:
        report['error']=str(exc);raise
    finally:
        try:
            if port is not None:port.close()
        finally:
            try:
                if paused:os.kill(a.supervisor_pid,signal.SIGCONT)
            finally:
                a.output.write_text(json.dumps(report,indent=2)+'\n')
                print(json.dumps(report),flush=True)

if __name__=='__main__':main()

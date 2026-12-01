"""Read one service-table snapshot via RAM and restore the known voice module."""
import argparse
import json
import struct
from ram_loader_host import RamPhone,RamSerial,ROOT,OUT

NAMES={0:'DUN',2:'Headset',3:'HeadsetAG',4:'HandsFree',5:'HandsFreeAG',
       8:'ObjectPush',9:'FileTransfer',13:'SyncMLClient',17:'SerialPort',
       23:'PANU',24:'NAP',33:'JSR_RFCOMM',35:'HID'}

def snapshot(phone,sid):
    size=phone.request(8,sid,1,*([0]*32))
    response=phone.command(9,sid,phone.last_sequence)
    if size!=104 or not response.startswith('+ERAM:D,'):raise ValueError('Invalid snapshot response')
    data=bytes.fromhex(response.split(',',1)[1])
    if len(data)!=104 or data[:3]!=b'BT\x02' or data[4]!=30:raise ValueError('Invalid snapshot schema')
    errors={1:'Firmware instruction mismatch',2:'Bluetooth table not initialized',
            3:'Bluetooth table address outside checked RAM bounds',4:'Table root changed during snapshot'}
    if data[3]:raise ValueError(errors.get(data[3],'Unknown inventory failure')+'; table root='+hex(struct.unpack_from('<I',data,100)[0]))
    slots=[]
    for i in range(30):
        state,service,enabled=data[8+3*i:11+3*i]
        if state:slots.append(dict(slot=i,state=state,service=service,
                                  name=NAMES.get(service,str(service)),enabled=enabled))
    return slots

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',required=True)
    args=parser.parse_args();serial=None;phone=None;sid=None;uploaded=False
    report=dict(status='started',flash_writes=False,bluetooth_writes=False,audio_used=False)
    voice=(OUT/'voice.ram').read_bytes()
    import hashlib
    if hashlib.sha256(voice).hexdigest()!='cadc1e759eebc828d53d79f1c0c78e515f8de6cd01321489d1c73cfe1637d797':
        raise ValueError('Known working voice module required for restore')
    try:
        serial=RamSerial(args.port);phone=RamPhone(serial);phone.identify()
        state=phone.state()
        if not state or not state['open'] or state['mode']!=1 or state['tag']!=100:
            raise ValueError('Open idle voice RAM screen required')
        sid=state['sid'];report['initial_state']=state
        report['module']=phone.upload(sid,(OUT/'bluetooth-inventory.ram').read_bytes());uploaded=True
        phone.request(5,sid);report['slots']=snapshot(phone,sid)
        report['status']='completed'
    except BaseException as error:
        report.update(status='failed',error=str(error));raise
    finally:
        try:
            if uploaded:
                phone.stop(sid);phone.upload(sid,voice)
                report['voice_restored']=True;report['final_state']=phone.state()
        except BaseException as error:
            report.update(status='cleanup_failed',cleanup_error=str(error))
            raise
        finally:
            if serial:serial.close()
            report['usb_released']=True
            (ROOT/'reports/bluetooth-inventory.json').write_text(json.dumps(report,indent=2)+'\n')
            print(json.dumps(report,indent=2))

if __name__=='__main__':main()

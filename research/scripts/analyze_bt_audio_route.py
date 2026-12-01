"""Record static stock PCM/audio route evidence. Never connects to a phone."""
import hashlib
import json
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def main():
    raw=ROOT/'build/main.raw'
    digest=hashlib.sha256(raw.read_bytes()).hexdigest()
    assert digest=='968f20406b2bf0539b4b64035038a0ebe572b1002998a4293b68fa0fd0b8d208'
    ranges=[(0x448fc7a0,0x448fc8f0),(0x448fd07c,0x448fd250),
            (0x448feb5c,0x448febf8),(0x448fc948,0x448fca94),
            (0x448fb550,0x448fb5a4)]
    parts=[]
    for start,end in ranges:
        parts.append(subprocess.check_output(['arm-none-eabi-objdump','-D','-b','binary',
            '-marm','-Mforce-thumb','--adjust-vma=0x44140000',
            f'--start-address={start}',f'--stop-address={end}',str(raw)],text=True))
    for target in ('0x44c06918','0x448fd07c','0x448fd198'):
        assert target in parts[0]
    evidence=ROOT/'research/w300-bt-audio-route-disassembly.txt'
    evidence.write_text('\n'.join(parts))
    report={
        'MAIN_sha256':digest,'hardware_executed':False,
        'evidence':str(evidence.relative_to(ROOT)),
        'stock_route_reconfigure':'0x448fc7a0',
        'route_selector_flag':'0x4c0495db',
        'PCM_request':'0x44c06919',
        'enabled_path':{'PCM_mode':2,'logical_channel':-4,
            'channel_allocators':['0x448fd07c','0x448fd198'],
            'configuration_getters':['0x448feb5c','0x448febbc'],
            'configuration_bytes':['0x4c0496b2','0x4c0496b5']},
        'disabled_path':{'PCM_mode':0,'logical_channels':[-2,-3]},
        'stock_audio_callback':{'entry':'0x448fc949','command_bytes_enable':[1,1],
            'command_bytes_disable':[1,0],'registration_caller':'0x448fb560',
            'callback_installer':'0x4490c945','stored_callback':'0x4c04a748',
            'public_request_ABI_verified':False},
        'local_microphone_to_SCO_verified':False,
        'SCO_to_local_earpiece_verified':False,
        'safe_public_route_API_bound':False,
        'conclusion':'Stock Bluetooth PCM switching is located, but direction and codec/DSP endpoints do not establish an HF microphone/earpiece bridge.',
        'next_evidence_needed':[
            'Trace the route selector writer and audio-manager request ownership',
            'Identify codec/DSP endpoints and distinguish AG/baseband from HF/local audio',
            'Verify paired setup/teardown before any live route change']}
    (ROOT/'research/w300-bt-audio-route.json').write_text(json.dumps(report,indent=2)+'\n')
    print('Recorded stock PCM route evidence; local microphone/earpiece bridge remains unverified.')

if __name__=='__main__':main()

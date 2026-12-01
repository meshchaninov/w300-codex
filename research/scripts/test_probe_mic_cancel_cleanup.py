"""After coordinated close, the outer CLI must not separately close AUC/route."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import probe_coreaudio_sco as host
from bt_hf_capsule_host import FIELDS
class Tests(unittest.TestCase):
    def test_verified_coordinator_suppresses_legacy_close(self):
        commands=[];serial=Mock();phone=Mock();phone.hf_status_retries=0
        phone.state.return_value=dict(sid=3,open=1,tag=215,mode=2)
        def snapshot(p,sid,command=0,**kw):
            commands.append(command)
            d=dict.fromkeys(FIELDS,0);d.update(hf_phase=5,sco_phase=2)
            if command in (14,16,17):
                for key in FIELDS[21:29]:d[key]=0
                d[FIELDS[21]]=2
            return d
        counter=iter(range(1000))
        def coordinated(*a,**kw):commands.append('coordinated');return dict(ordered_stop_verified=True)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'reports').mkdir()
            with patch.object(host,'ROOT',root),patch.object(host,'RamSerial',return_value=serial),patch.object(host,'RamPhone',return_value=phone),patch.object(host,'snapshot',side_effect=snapshot),patch.object(host.subprocess,'run',return_value=Mock(stdout='',returncode=0)),patch.object(host.time,'monotonic',side_effect=lambda:next(counter)),patch.object(host.time,'sleep'),patch('sys.argv',['probe','--port','fixture','--mic-cancel','--accept','--measure','--local-audio']),patch('bt_hf_route_fields_snapshot.apply',side_effect=lambda p,sid,r,**kw:r.update(route_apply_attempted=True)),patch('bt_hf_mic_cancel_snapshot.run',side_effect=coordinated),patch('bt_hf_route_fields_snapshot.release_pcm_line',side_effect=AssertionError('duplicate route release')),patch('bt_hf_route_fields_snapshot.restore',side_effect=AssertionError('duplicate route restore')),patch.object(host,'close_local_audio',side_effect=AssertionError('independent AUC close')):
                host.main()
            r=json.loads(next((root/'reports').glob('*.json')).read_text())
        self.assertTrue(r['ordered_stop_verified']);self.assertEqual(r['status'],'ordered_audio_stop_verified')
        self.assertEqual(commands.count('coordinated'),1);self.assertNotIn(15,commands)
        self.assertEqual(r['volume_recovery'],'no_journal_no_volume_mutation')
        serial.close.assert_called_once()
if __name__=='__main__':unittest.main()

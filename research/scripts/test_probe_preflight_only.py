"""Exercise the real host CLI path; a valid route must still never trigger DSP."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import probe_coreaudio_sco as host
from bt_hf_capsule_host import FIELDS


class Tests(unittest.TestCase):
    def test_valid_route_in_preflight_only_never_applies_or_patches(self):
        self.check_cli('--mic-long',201)

    def test_two_second_probe_preflight_never_applies_or_patches(self):
        self.check_cli('--mic-audible',205)

    def test_pcm_line_preflight_never_applies_or_patches(self):
        self.check_cli("--pcm-line",207)

    def test_pcm_line_route_only_teardown_order_no_DSP(self):
        self.check_cli("--pcm-line",207,apply_only=True)

    def test_route_pcm_cache_teardown_and_reads_no_DSP(self):
        with patch("bt_hf_codec_cache_snapshot.read",return_value={"cache_hex":"fixture"}) as reader:
            self.check_cli("--route-pcm-cache",208,apply_only=True)
        self.assertEqual(reader.call_count,3)
        self.assertTrue(all(c.kwargs["expected_tag"]==208 for c in reader.call_args_list))

    def test_mic_input_preflight_and_route_cleanup(self):
        self.check_cli("--mic-input",210)
        self.check_cli("--mic-input",210,apply_only=True)

    def test_mic_speaking_preflight_and_route_cleanup(self):
        self.check_cli("--mic-speaking",212)
        self.check_cli("--mic-speaking",212,apply_only=True)

    def test_mic_cancel_preflight_and_route_cleanup(self):
        self.check_cli("--mic-cancel",215)
        self.check_cli("--mic-cancel",215,apply_only=True)

    def check_cli(self,flag,tag,apply_only=False):
        closed=[False];commands=[]
        def read(p,sid,cmd=0,**kw):
            commands.append(cmd)
            d=dict.fromkeys(FIELDS,0);d.update(hf_phase=5,sco_phase=2)
            if cmd==15:
                if apply_only:self.assertIn('pcm_release',commands)
                closed[0]=True
            if cmd in (14,15,16):
                for key in FIELDS[21:29]:d[key]=0
                d[FIELDS[21]]=0 if closed[0] else 2
            return d
        serial=Mock();phone=Mock();phone.hf_status_retries=0;phone.state.return_value=dict(sid=1,open=1,tag=tag,mode=2)
        proc=Mock();proc.poll.return_value=0;proc.returncode=0;proc.communicate.return_value=('done',None)
        counter=iter(range(0,1000,2))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'reports').mkdir()
            with patch.object(host,'ROOT',root),patch.object(host,'RamSerial',return_value=serial),patch.object(host,'RamPhone',return_value=phone),patch.object(host,'snapshot',side_effect=read),patch.object(host.subprocess,'run',return_value=Mock(stdout='',returncode=0)),patch.object(host.subprocess,'Popen',return_value=proc),patch.object(host.time,'monotonic',side_effect=lambda:next(counter)),patch.object(host.time,'sleep'),patch('sys.argv',['probe','--port','fixture',flag,'--accept','--measure','--local-audio','--route-apply-only' if apply_only else '--route-preflight-only']),patch('bt_hf_route_fields_snapshot.preflight') as preflight,patch('bt_hf_route_fields_snapshot.apply',side_effect=(lambda p,sid,report,**kw:report.update(route_apply_attempted=True)) if apply_only else AssertionError('route write forbidden')) as apply,patch('bt_hf_route_fields_snapshot.release_pcm_line',side_effect=lambda *a,**kw:commands.append('pcm_release')) as release,patch('bt_hf_route_fields_snapshot.restore') as restore,patch('bt_hf_dsp_pcm_codec_window_snapshot.run',side_effect=AssertionError('DSP forbidden')) as dsp:
                host.main()
            r=json.loads(next((root/'reports').glob('*.json')).read_text())
            if apply_only:
                self.assertTrue(r['route_apply_attempted']);apply.assert_called_once();release.assert_called_once();restore.assert_called_once();preflight.assert_not_called()
            else:
                self.assertTrue(r['route_preflight_completed']);preflight.assert_called_once();apply.assert_not_called();release.assert_not_called()
            self.assertNotIn('dsp_pause_attempted',r)
            if not apply_only:self.assertNotIn('route_apply_attempted',r)
            self.assertEqual(r['local_audio_final']['phase'],0)
            dsp.assert_not_called()
            self.assertEqual(commands.count(14),1);self.assertEqual(commands.count(15),1)
            serial.close.assert_called_once()

if __name__=='__main__':unittest.main()

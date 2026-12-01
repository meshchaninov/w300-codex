import struct,unittest
from test_route_mic_long_snapshot import Tests as BaseTests
from test_route_crossbridge_decoder import Phone
from auc_dispatch_capsule_host import snapshot
class Tests(BaseTests):
    expected_tag=212
    def good(self):
        v=super().good();v.update(codec_input_active=True,codec_flag_bit5='native_input_state23',
                                 codec_registers={'0xc0':0x57,'0xc5':0x90,'0xc9':0x10},codec_partial_hex='579010fc')
        return v
    def test_input_activity_preserved_without_inference_from_gain(self):
        for active in (False,True):
            value=self.good();value['codec_input_active']=active
            result,_=self.invoke(value)
            self.assertEqual(result['codec_input_active'],active)
            self.assertFalse(result['duplex_audio_verified'])
    def test_p17_wire_layout_distinguishes_input_flag_from_old_loopback_flag(self):
        for tag in (211,212):
            for active in (False,True):
                p=Phone(tag);v=[0]*32;v[29]=65535
                v[30]=0x90573000;v[31]=((0xdc|(int(active)<<5))<<24)|0x101010
                p.raw=struct.pack('<32I',*v)
                r=snapshot(p,1,19,expected_tag=tag)
                self.assertEqual(r['codec_registers'],{'0xc0':0x57,'0xc5':0x90,'0xc9':0x10})
                self.assertEqual(r['codec_input_active'],active)
                self.assertEqual(r['codec_flag_bit5'],'native_input_state23')
                self.assertEqual(r['mic_last_sample_signed'],-1)
                self.assertEqual(r['slot_config8'],0x1010)
if __name__=='__main__':unittest.main()

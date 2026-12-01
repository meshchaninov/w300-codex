import unittest
from unittest.mock import Mock
from bt_hf_codec_cache_snapshot import read


class Tests(unittest.TestCase):
    def phone(self, changed=False):
        p=Mock();p.last_sequence=1
        p.state.return_value=dict(sid=1,open=1,mode=2,tag=185)
        p.request.return_value=128
        rows=[bytes([page])*128 for page in range(6)]
        second=rows.copy()
        if changed:second[-1]=bytes([7])*128
        p.command.side_effect=['+ERAM:D,'+row.hex() for row in rows+second]
        return p,rows

    def test_two_equal_passes_are_stable(self):
        p,rows=self.phone();r=read(p,1)
        self.assertTrue(r['stable_two_reads']);self.assertFalse(r['physical_register_readback'])
        self.assertEqual(bytes.fromhex(r['cache_hex']),b''.join(rows))
        self.assertEqual([c.args[3] for c in p.request.call_args_list],list(range(50<<8,56<<8,256))*2)

    def test_changed_cache_is_not_stable(self):
        p,_=self.phone(True);self.assertFalse(read(p,1)['stable_two_reads'])

    def test_changed_screen_does_not_read(self):
        p,_=self.phone();p.state.return_value['tag']=183
        with self.assertRaises(RuntimeError):read(p,1)
        p.request.assert_not_called()

    def test_short_page_stops_without_retry(self):
        p,_=self.phone();p.request.return_value=127
        with self.assertRaises(RuntimeError):read(p,1)
        self.assertEqual(p.request.call_count,1)

    def test_control_state_exact_bytes_and_tag(self):
        p,_=self.phone();p.state.return_value['tag']=187
        rows=[bytes([page])*128 for page in range(6)]+[bytes(range(96))]
        p.request.side_effect=([128]*6+[96])*2
        p.command.side_effect=['+ERAM:D,'+row.hex() for row in rows*2]
        r=read(p,1,include_state=True)
        self.assertTrue(r['stable_two_reads'])
        self.assertEqual(r['software_state_hex'],bytes(range(64)).hex())
        self.assertEqual(r['profile_state_hex'],bytes(range(64,96)).hex())
        self.assertEqual(r['bytes'],768)

    def test_control_change_is_not_a_stable_snapshot(self):
        p,_=self.phone();p.state.return_value['tag']=187
        rows=[bytes(128)]*6+[bytes(96)]
        p.request.side_effect=([128]*6+[96])*2
        p.command.side_effect=['+ERAM:D,'+row.hex() for row in rows+rows[:-1]+[bytes([1])*96]]
        self.assertFalse(read(p,1,include_state=True)['stable_two_reads'])


if __name__=='__main__':unittest.main()

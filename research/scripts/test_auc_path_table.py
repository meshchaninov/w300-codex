"""Execute stock AUC allocation bookkeeping; no DSP or handset access.

Earlier admission/endpoint allocation is intentionally skipped. These tests
establish the record stride, count update, handle, tag and sender PID fields,
not that arbitrary concurrent audio paths are safe for our DSP bridge.
"""
import json,struct,unittest
from unicorn.arm_const import UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_SP
from test_audio_path import AudioMachine,build
from test_bt_native import ROOT,P,DATA

BASE=0x4c0494f8

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names=build()
    def test_original_bookkeeping_records_sender_tag_and_handle(self):
        for index in (0,1,9):
            with self.subTest(index=index):
                m=AudioMachine(self.blob,self.names);u=m.u;sp=0x10dd00
                tag=0x71000000+index;pid=0x12000+index
                u.mem_write(BASE,bytes(256));u.mem_write(BASE+202,b'\1')
                u.mem_write(sp,bytes(80));u.mem_write(sp+8,b'\0\xff\0\xff')
                u.mem_write(sp+12,P(2));u.mem_write(sp+44,P(0))
                u.mem_write(sp+56,P(tag));u.mem_write(sp+60,P(pid))
                for reg,value in ((UC_ARM_REG_SP,sp),(UC_ARM_REG_R4,BASE+200),
                                  (UC_ARM_REG_R5,3),(UC_ARM_REG_R6,BASE+20*index)):
                    u.reg_write(reg,value)
                u.emu_start(0x448fb81b,0x448fb898,count=1000)
                record=bytes(u.mem_read(BASE+index*20,20))
                self.assertEqual(u.mem_read(BASE+202,1),b'\2')
                self.assertEqual(record[0],1)
                self.assertEqual(record[1:7],b'\1\3\0\xff\0\xff')
                self.assertEqual(record[8],2)
                self.assertEqual(struct.unpack_from('<II',record,12),(tag,pid))

if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (ROOT/'research/w300-auc-path-table.json').write_text(json.dumps(dict(
        passed=r.wasSuccessful(),hardware_access=False,
        table_address=hex(BASE),records=10,stride=20,count_address=hex(BASE+202),
        native_range=['0x448fb81a','0x448fb898'],
        fields=dict(active=0,handle=[1,7],frequency=2,priority=8,request_tag=12,client_pid=16),
        sender_evidence='Stock handler 0x448fee24 obtains sender through 0x44ca6270 and passes it as final stack argument to 0x448fb644.',
        limitations=['Admission and physical allocation skipped','Record capture is not atomic','Second path origin remains unknown until handset capture']
    ),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())

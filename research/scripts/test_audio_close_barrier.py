"""Actual ARM close barrier + stock AUC ABI; DSP/route states injected.

This proves deferred close requests, not Bluetooth/DSP hardware operation.
No uploadable RAM module is created and the handset is never accessed.
"""
import json,struct,unittest
from test_audio_path import AudioMachine,PATH,CONF,TAG
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
from test_bt_native import DATA,PID,P
OUT=ROOT/'build/audio-close-barrier-offline'
DSP=DATA+0x9000;ROUTE=DATA+0xa000;BIND=DATA+0xb000
FIELDS={
 'dsp':('phase','pending','error','controller_pid','lease.phase','lease.owner',
        'audio.pid','audio.bluetooth_pid','audio.active','audio.busy',
        'audio.monitor_dirty','audio.port.uncertain','audio.monitor_writes',
        'audio.port.sends','audio.pause_used','audio.sampled','audio.auc_calls',
        'audio.callback_pid','audio.sample'),
 'route':('pid','controller_pid','auc_pid','phase','sequence','busy','held','cancel',
          'error','native_status','touched','backup','expected')}
def build():
    OUT.mkdir(exist_ok=True);objects=[]
    extra=['-DCODEX_DSP_PAUSE=10','-DCODEX_ROUTE_PCM_LINE']
    for stem in ('audio_path','dsp_bridge_status','audio_close_barrier'):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,*extra,'-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    elf=OUT/'barrier.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),
        '-e','audio_barrier_ready','-o',str(elf),*objects)
    blob,meta=package(elf,223,0)
    names=[]
    for kind,fields in FIELDS.items():
        typ='DspBridgeSession' if kind=='dsp' else 'RouteOwner'
        names.extend('offsetof('+typ+','+name+')' for name in fields)
    (OUT/'offsets.c').write_text('#include "audio_close_barrier.h"\n#include <stddef.h>\nconst unsigned offsets[]={'+','.join(names)+'};\n')
    run('arm-none-eabi-gcc',*FLAGS,*extra,'-I',str(ROOT/'native/ram'),'-c',str(OUT/'offsets.c'),'-o',str(OUT/'offsets.o'))
    run('arm-none-eabi-objcopy','-O','binary','--only-section=.rodata',str(OUT/'offsets.o'),str(OUT/'offsets.bin'))
    raw=(OUT/'offsets.bin').read_bytes();values=iter(struct.unpack('<'+'I'*(len(raw)//4),raw))
    offsets={kind:{key:next(values) for key in fields} for kind,fields in FIELDS.items()}
    (OUT/'offsets.json').write_text(json.dumps(offsets,indent=2)+'\n')
    (OUT/'plan.json').write_text(json.dumps(dict(image_bytes=meta['image_bytes'],sha256=sha(blob),
       hardware_tested=False,HFP_integration=False,uploadable_package=False),indent=2)+'\n')
    return blob,symbols(elf),offsets

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.blob,cls.names,cls.offsets=build()
    def setUp(self):
        self.m=AudioMachine(self.blob,self.names);self.m.config()
        self.m.u.mem_map(0x4c048000,4096);self.m.u.mem_map(0x4c04a000,4096)
        self.m.u.mem_write(0x4c04a748,P(0x448fc949))
        self.m.u.mem_write(BIND,struct.pack('<3I',PATH,DSP,ROUTE))
        self.field('dsp','phase',5);self.field('dsp','controller_pid',77)
        self.field('dsp','audio.pid',100);self.field('dsp','audio.bluetooth_pid',PID)
        self.field('route','pid',101);self.field('route','controller_pid',77)
        self.field('route','auc_pid',PID)
    def field(self,kind,name,value):
        self.m.u.mem_write((DSP if kind=='dsp' else ROUTE)+self.offsets[kind][name],P(value))
    def samples(self,values):
        self.m.u.mem_write(DSP+self.offsets['dsp']['audio.sample'],struct.pack('<8I',*values))
    def restored(self):
        for name,value in {'lease.phase':4,'lease.owner':DSP,'audio.monitor_writes':149,
                'audio.port.sends':12,'audio.pause_used':1,'audio.sampled':1,
                'audio.auc_calls':1,'audio.callback_pid':PID}.items():self.field('dsp',name,value)
        self.samples([0,12,0x68b5b0d8,3,0x10001,0x10001,1203,(12<<16)|149])
    def ready(self):return self.m.call('audio_barrier_ready',BIND)
    def begin(self):self.assertEqual(self.m.call('audio_path_begin',PATH,TAG,CONF),1)
    def feed(self,id=0x3c8f,status=0,tag=TAG,length=24):
        b=bytearray(24);struct.pack_into('<II',b,0,id,tag);b[8]=status
        b[15:21]=b'\x21\x00\x01\xff\x02\xff'
        self.m.u.mem_write(DATA+768,bytes(b))
        return self.m.call('audio_barrier_feed',BIND,DATA+768,length)
    def stop(self):return self.m.call('audio_barrier_stop',BIND)
    def close_count(self):return sum(s[:4]==P(0x3c59) for s in self.m.sent)
    def test_unmodified_cancel_can_close_without_DSP_access(self):
        self.assertEqual(self.ready(),1);self.begin();self.feed()
        self.assertEqual(self.stop(),1);self.assertEqual(self.close_count(),1)
        self.feed(0x3c90);self.assertEqual(self.m.word(PATH),0)
    def test_full_restoration_permits_exactly_one_close(self):
        self.restored();self.begin();self.feed()
        for _ in range(5):self.stop()
        self.assertEqual(self.close_count(),1)
        self.feed(0x3c90)
        for _ in range(3):self.assertEqual(self.stop(),0)
        self.assertEqual(self.close_count(),1)
    def test_active_DSP_retains_open_descriptor_until_done(self):
        self.field('dsp','phase',3);self.begin();self.feed()
        for _ in range(3):self.stop()
        self.assertEqual(self.m.word(PATH),2);self.assertEqual(self.close_count(),0)
        self.field('dsp','phase',5);self.restored();self.stop()
        self.assertEqual(self.close_count(),1)
    def test_late_open_reply_does_not_bypass_barrier(self):
        self.field('dsp','phase',2);self.begin();self.stop();self.feed()
        self.assertEqual(self.m.word(PATH),2);self.assertEqual(self.m.word(PATH+12),1)
        self.assertEqual(self.close_count(),0)
        self.field('dsp','phase',5);self.stop();self.assertEqual(self.close_count(),1)
    def test_late_open_closes_when_proof_already_ready(self):
        self.begin();self.stop();self.feed();self.assertEqual(self.close_count(),1)
    def test_route_pcm_ack_and_actual_cache_must_both_match(self):
        self.restored();self.begin();self.feed()
        for name,value in {'phase':4,'busy':1,'held':1,'cancel':1,'touched':5}.items():self.field('route',name,value)
        self.m.u.mem_write(ROUTE+self.offsets['route']['backup']+16,P(1))
        self.m.u.mem_write(ROUTE+self.offsets['route']['expected']+16,P(1))
        self.stop();self.assertEqual(self.close_count(),0)
        self.field('route','touched',4);self.stop();self.assertEqual(self.close_count(),0)
        self.m.u.mem_write(0x4c0489e9+196,b'\x04');self.stop()
        self.assertEqual(self.close_count(),1)
    def test_dirty_ambiguous_or_incomplete_DSP_never_closes(self):
        for name,value in {'phase':6,'pending':2,'audio.active':1,'audio.busy':1,
                'audio.monitor_dirty':1,'audio.port.uncertain':1,'audio.port.sends':11,
                'audio.monitor_writes':148,'lease.phase':3,'lease.owner':DSP+4,
                'audio.callback_pid':PID+1,'audio.sampled':0,'audio.auc_calls':0}.items():
            self.setUp();self.restored();self.field('dsp',name,value)
            self.begin();self.feed();self.stop();self.assertEqual(self.close_count(),0,name)
    def test_corrupted_restore_evidence_never_closes(self):
        for index in (1,2,3,4,5,7):
            self.setUp();self.restored()
            at=DSP+self.offsets['dsp']['audio.sample']+index*4
            self.m.u.mem_write(at,P(self.m.word(at)^1))
            self.assertEqual(self.ready(),0,index)
    def test_foreign_provider_hook_and_route_error_refuse(self):
        for kind,name,value in [('dsp','controller_pid',78),('route','auc_pid',PID+1),
                ('route','sequence',1),('route','error',2),('route','native_status',1),
                ('route','phase',5),('route','touched',1),('dsp','audio.pid',0)]:
            self.setUp();self.field(kind,name,value);self.assertEqual(self.ready(),0,(kind,name))
        self.setUp();self.m.u.mem_write(0x4c04a748,P(0x1235));self.assertEqual(self.ready(),0)
    def test_failed_close_pins_handle_and_is_not_resent(self):
        self.begin();self.feed();self.stop();self.feed(0x3c90,status=6)
        for _ in range(4):self.stop()
        self.assertEqual(self.close_count(),1);self.assertEqual(self.m.word(PATH),4)
        self.assertEqual(bytes(self.m.u.mem_read(PATH+16,1)),b'\x21')
    def test_stale_or_short_open_reply_preserves_cancel(self):
        self.begin();self.stop()
        for tag,length in ((TAG-1,24),(TAG,20)):
            self.assertEqual(self.feed(tag=tag,length=length),-1)
            self.assertEqual(self.m.word(PATH+12),1);self.assertEqual(self.close_count(),0)
    def test_rejected_open_never_requests_close(self):
        self.begin();self.stop();self.feed(status=6)
        self.assertEqual(self.m.word(PATH),0);self.assertEqual(self.close_count(),0)
    def test_previous_timeout_does_not_hide_verified_rollback(self):
        self.restored();self.field('dsp','error',8);self.assertEqual(self.ready(),1)
    def test_route_admission_refusal_needs_no_owned_fields(self):
        self.field('route','error',1);self.assertEqual(self.ready(),1)
        for name in ('busy','held','touched','phase','native_status'):
            self.setUp();self.field('route','error',1);self.field('route',name,1)
            self.assertEqual(self.ready(),0,name)

if __name__=='__main__':
    r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    (OUT/'verification.json').write_text(json.dumps(dict(passed=r.wasSuccessful(),tests=r.testsRun,
        hardware_executed=False,HFP_integrated=False,DSP_and_route_state_injected=True,
        stock_AUC_close_wrapper_executed=True,library_sha256=sha(Tests.blob)),indent=2)+'\n')
    raise SystemExit(not r.wasSuccessful())

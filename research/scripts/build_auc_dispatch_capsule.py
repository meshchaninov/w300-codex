"""Build a RAM-resident worker and its detachable launcher. No flash/USB.

The worker image is relocated into its own boot-lifetime allocation before
creating an OSE process. Upload module banks may then be replaced safely.
"""
import json,zlib,struct
from build_ram_loader import ROOT,FLAGS,run,package,symbols,sha
OUT=ROOT/'build/auc-dispatch-capsule-v1'
def build(*,out=None,tag=147,dsp_read=False,dsp_block=False,dsp_same_value=False,dsp_pause=False,codec_window=False,sample_trace=False,mic_tail=False,mic_long=False,mic_audible=False,mic_input=False,mic_speaking=False,mic_cancel=False,mic_call_probe=False,call_repeat=False):
    # Local binding preserves the original build/output when no options given.
    OUT=out or globals()['OUT']
    extra=[f'-DCODEX_DSP_READ={int(dsp_read)}'] if dsp_read else []
    if call_repeat:
        assert mic_call_probe
        extra.append('-DCODEX_CALL_REPEAT')
    if mic_call_probe:
        assert mic_cancel
        extra.append('-DCODEX_MIC_CALL_PROBE')
    if mic_cancel:
        assert mic_speaking
        extra.append("-DCODEX_MIC_CANCEL")
    if mic_speaking:
        assert mic_input
        extra.append("-DCODEX_MIC_SPEAKING")
    if mic_input:
        assert mic_audible
        extra+=["-DCODEX_MIC_INPUT"]
    if mic_audible:
        assert mic_long
        extra+=["-DCODEX_MIC_AUDIBLE"]
    if mic_long:
        assert mic_tail
        extra+=["-DCODEX_MIC_LONG"]
    if mic_tail:
        assert codec_window and dsp_pause==10 and not sample_trace
        extra+=["-DCODEX_MIC_TAIL"]
    if sample_trace:
        assert codec_window and dsp_pause==10
        extra+=["-DCODEX_SAMPLE_TRACE"]
    if codec_window:
        assert dsp_pause==10 and dsp_read
        extra+=['-DCODEX_CODEC_WINDOW']
    if dsp_pause:
        assert dsp_read and not dsp_block and not dsp_same_value
        extra+=[f'-DCODEX_DSP_PAUSE={int(dsp_pause)}']
        if dsp_pause==10:extra+=['-I',str(ROOT/('build/dsp-pcm-mic-tail-candidate' if mic_tail else 'build/dsp-pcm-crossbridge-trace-candidate' if sample_trace else 'build/dsp-pcm-crossbridge-candidate'))]
        if dsp_pause==9:extra+=['-I',str(ROOT/'build/dsp-pcm-loopback-candidate')]
        if dsp_pause==8:extra+=['-I',str(ROOT/'build/dsp-pcm-rolling-candidate')]
        if dsp_pause==7:extra+=['-I',str(ROOT/'build/dsp-pcm-capture-candidate')]
        if dsp_pause==6:extra+=['-I',str(ROOT/'build/dsp-pcm-loopback-candidate')]
        if dsp_pause==5:extra+=['-I',str(ROOT/'build/dsp-pcm-slot-candidate')]
        if dsp_pause==4:extra+=['-I',str(ROOT/'build/dsp-pcm-monitor-candidate')]
    if dsp_same_value:
        assert dsp_read and not dsp_block
        extra+=['-DCODEX_DSP_SAME_VALUE=1']
    if dsp_block:
        assert dsp_read
        extra+=['-DCODEX_DSP_BLOCK=1']
    OUT.mkdir(exist_ok=True);objects=[]
    for stem in (('auc_dispatch_owner','dsp_port_transaction') if dsp_pause else ('auc_dispatch_owner',)):
        obj=OUT/(stem+'.o');objects.append(str(obj))
        run('arm-none-eabi-gcc',*FLAGS,*extra,'-DREAD_CHIP_ID=1','-c',str(ROOT/'native/ram'/(stem+'.c')),'-o',str(obj))
    obj=OUT/'worker_entry.o';objects.append(str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/bt_radio_entry.S'),'-o',str(obj))
    elf=OUT/'worker.elf'
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-e','bt_radio_probe','-o',str(elf),*objects)
    payload,meta=package(elf,tag,0);names=symbols(elf)
    (OUT/'worker.payload').write_bytes(payload)
    header=['#define CAPSULE_CRC '+str(zlib.crc32(payload))+'u',
            '#define CAPSULE_IMAGE_SIZE '+str(meta['image_bytes'])+'u',
            '#define CAPSULE_RELOCS '+str(len(meta['relocations']))+'u']
    for macro,name in (('PROBE','bt_radio_probe'),('SNAPSHOT','bt_radio_snapshot'),('CANCEL','bt_radio_cancel')):
        header.append('#define CAPSULE_'+macro+' '+str(names[name]|1)+'u')
    if dsp_block:header.append('#define CAPSULE_COPY '+str(names['bt_radio_block_copy']|1)+'u')
    header.append('static const u8 capsule_payload[]={'+','.join(map(str,payload))+'};')
    (OUT/'capsule_payload.h').write_text('\n'.join(header)+'\n')
    obj=OUT/'launcher.o';cpu=OUT/'cpu.o';outer=OUT/'launcher.elf'
    run('arm-none-eabi-gcc',*FLAGS,*extra,'-I',str(OUT),'-c',str(ROOT/'native/ram/auc_dispatch_capsule.c'),'-o',str(obj))
    run('arm-none-eabi-gcc','-mcpu=arm926ej-s','-c',str(ROOT/'native/ram/cpu.S'),'-o',str(cpu))
    run('arm-none-eabi-ld','--emit-relocs','-T',str(ROOT/'native/ram/module.ld'),'-o',str(outer),str(obj),str(cpu))
    blob,outer_meta=package(outer,tag,108);(OUT/'capsule.ram').write_bytes(blob)
    report={'worker':meta,'launcher':outer_meta,'launcher_sha256':sha(blob),'worker_sha256':sha(payload),
        'persistent_allocation_bytes_max':16+(276 if dsp_pause>=4 else 268 if dsp_pause==3 else 256 if dsp_pause else 996 if dsp_block else 220 if dsp_same_value else 216)+31+meta['image_bytes'],'OSE_stack_bytes':16384,
        'allocation_lifetime':'until handset reboot; one capsule per environment key',
        'flash_writes':False,'microphone':False,'SCO':False,'HFP':False,'hardware_verified':False,
        'DSP_read_only_transaction':bool(dsp_read and not dsp_same_value and not dsp_pause),'DSP_block_read':dsp_block,
        'DSP_source_stop_resume':dsp_pause,
        'DSP_temporary_name_write':dsp_pause==3,
        'DSP_same_value_write':dsp_same_value,'DSP_program_writes':dsp_pause>=4,'PCM_direct_register_writes':dsp_pause>=5,'BT_FIFO_loopback':dsp_pause==6}
    (OUT/'plan.json').write_text(json.dumps(report,indent=2)+'\n');return report
if __name__=='__main__':print(build())

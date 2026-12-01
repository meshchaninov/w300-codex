import Foundation
import CoreAudio
import Darwin

// Binary stdout: mono float32 LE 8000 Hz, 160 samples/frame. JSON diagnostics
// go to stderr. Stdin: <u32 kind,u32 bytes> + payload. Kind1: float32 PCM;
// kind2: discard queued old reply (zero payload). No audio-default/input-volume setters.
// An explicit --device-output-volume changes only the paired W300 output.
// CoreAudio callbacks never wait, allocate, or perform file/pipe operations.
func emit(_ object:[String:Any]) {
    guard let data=try? JSONSerialization.data(withJSONObject:object,options:[.sortedKeys]) else {return}
    FileHandle.standardError.write(data);FileHandle.standardError.write(Data([10]))
}
func address(_ selector:AudioObjectPropertySelector,_ scope:AudioObjectPropertyScope=kAudioObjectPropertyScopeGlobal)->AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector:selector,mScope:scope,mElement:kAudioObjectPropertyElementMain)
}
func number(_ id:AudioObjectID,_ selector:AudioObjectPropertySelector)->UInt32? {
    var a=address(selector),v:UInt32=0,n:UInt32=4
    guard AudioObjectGetPropertyData(id,&a,0,nil,&n,&v)==noErr,n==4 else{return nil};return v
}
func uid(_ id:AudioObjectID)->String {
    var a=address(kAudioDevicePropertyDeviceUID),v:Unmanaged<CFString>?
    var n=UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(id,&a,0,nil,&n,&v)==noErr else{return ""}
    return v?.takeRetainedValue() as String? ?? ""
}
func validFormat(_ id:AudioObjectID,_ scope:AudioObjectPropertyScope)->Bool {
    var a=address(kAudioDevicePropertyStreamFormat,scope),f=AudioStreamBasicDescription()
    var n=UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
    return AudioObjectGetPropertyData(id,&a,0,nil,&n,&f)==noErr &&
      f.mFormatID==kAudioFormatLinearPCM && f.mFormatFlags & kAudioFormatFlagIsFloat != 0 &&
      f.mFormatFlags & kAudioFormatFlagIsBigEndian == 0 && f.mBitsPerChannel==32 &&
      f.mChannelsPerFrame==1 && f.mBytesPerFrame==4 && f.mSampleRate==8000
}
func defaultUIDs()->[String] {
    [kAudioHardwarePropertyDefaultInputDevice,kAudioHardwarePropertyDefaultOutputDevice].map {
        number(AudioObjectID(kAudioObjectSystemObject),$0).map(uid) ?? ""
    }
}
func scalarVolume(_ id:AudioObjectID,_ scope:AudioObjectPropertyScope)->Float32? {
    var a=address(kAudioDevicePropertyVolumeScalar,scope),value:Float32=0,size:UInt32=4
    guard AudioObjectGetPropertyData(id,&a,0,nil,&size,&value)==noErr,
          size==4,value.isFinite,value>=0,value<=1 else{return nil}
    return value
}
func setVolumeIfNeeded(_ before:Float32, _ desired:Float32,
                       write:(inout Float32)->OSStatus)->(status:OSStatus,written:Bool) {
    if abs(before-desired)<0.001 { return (noErr,false) }
    var value=desired
    return (write(&value),true)
}
func readExactly(_ count:Int)->Data? {
    var data=Data();data.reserveCapacity(count)
    while data.count<count {
        guard let chunk=try? FileHandle.standardInput.read(upToCount:count-data.count),!chunk.isEmpty else{return nil}
        data.append(chunk)
    }
    return data
}
func word(_ data:Data,_ offset:Int)->UInt32 {
    data.withUnsafeBytes{ raw in raw.loadUnaligned(fromByteOffset:offset,as:UInt32.self).littleEndian }
}
func option(_ name:String,_ fallback:Double)->Double {
    let a=CommandLine.arguments
    guard let i=a.firstIndex(of:name),i+1<a.count,let value=Double(a[i+1]),value.isFinite else{return fallback}
    return value
}
let seconds=option("--seconds",30),inputGain=option("--input-gain",1),outputGain=option("--output-gain",0.25)
let deviceOutputVolume=option("--device-output-volume",-1)
guard !CommandLine.arguments.contains("--device-output-volume") || (0...1).contains(deviceOutputVolume) else{
    emit(["event":"invalid_output_volume"]);exit(2)
}
let untilStopped=CommandLine.arguments.contains("--until-stopped")
guard !(untilStopped && CommandLine.arguments.contains("--seconds")) else {emit(["event":"invalid_options"]);exit(2)}
guard (1...600).contains(seconds),(0.1...128).contains(inputGain),(0...1).contains(outputGain) else {
    emit(["event":"invalid_options"]);exit(2)
}
if CommandLine.arguments.contains("--self-test") {
    var volumeWrites=0
    let skipped=setVolumeIfNeeded(0.85,0.85) { _ in volumeWrites+=1;return noErr }
    precondition(!skipped.written && skipped.status==noErr && volumeWrites==0)
    let changed=setVolumeIfNeeded(0.3,0.85) { value in
        precondition(abs(value-0.85)<0.001);volumeWrites+=1;return OSStatus(-1)
    }
    precondition(changed.written && changed.status == -1 && volumeWrites==1)
    guard let ring=w300_ring_create(1024),let control=w300_control_create() else{exit(2)}
    let values:[Float]=[1,2,3,4]
    var out=[Float](repeating:99,count:8)
    values.withUnsafeBufferPointer{precondition(w300_ring_write(ring,$0.baseAddress,4)==4)}
    out.withUnsafeMutableBufferPointer{precondition(w300_ring_read(ring,$0.baseAddress,8)==4)}
    precondition(out==[1,2,3,4,0,0,0,0]);w300_control_stop(control);precondition(w300_control_stopped(control)==1)
    w300_ring_destroy(ring);w300_control_destroy(control)
    emit(["event":"self_test_passed","hardware_access":false]);exit(0)
}
let targetURL=URL(fileURLWithPath:"build/bluetooth/target.json")
guard let data=try? Data(contentsOf:targetURL),let target=(try? JSONSerialization.jsonObject(with:data)) as? [String:Any],let peer=target["address"] as? String else{
    emit(["event":"missing_paired_target"]);exit(2)
}
func normalized(_ s:String)->String{s.lowercased().filter{$0.isHexDigit}}
let system=AudioObjectID(kAudioObjectSystemObject)
var a=address(kAudioHardwarePropertyDevices),size:UInt32=0
guard AudioObjectGetPropertyDataSize(system,&a,0,nil,&size)==noErr else{exit(3)}
var devices=[AudioObjectID](repeating:0,count:Int(size)/4)
guard AudioObjectGetPropertyData(system,&a,0,nil,&size,&devices)==noErr else{exit(3)}
func matches(_ suffix:String)->[AudioObjectID] {
    devices.filter{let u=uid($0);return u.lowercased().hasSuffix(suffix) && normalized(String(u.dropLast(suffix.count)))==normalized(peer)}
}
let inputs=matches(":input"),outputs=matches(":output")
guard inputs.count==1,outputs.count==1 else{emit(["event":"target_unavailable","inputs":inputs.count,"outputs":outputs.count]);exit(3)}
let input=inputs[0],output=outputs[0]
guard number(input,kAudioDevicePropertyTransportType)==kAudioDeviceTransportTypeBluetooth,
      number(output,kAudioDevicePropertyTransportType)==kAudioDeviceTransportTypeBluetooth,
      validFormat(input,kAudioDevicePropertyScopeInput),validFormat(output,kAudioDevicePropertyScopeOutput) else{
    emit(["event":"unsupported_target_format"]);exit(4)
}
let defaults=defaultUIDs()
guard let mic=w300_ring_create(1024),let reply=w300_ring_create(1024),let control=w300_control_create() else{exit(4)}
var inputIO:AudioDeviceIOProcID?,outputIO:AudioDeviceIOProcID?
let createIn=AudioDeviceCreateIOProcIDWithBlock(&inputIO,input,nil){_,buffer,_,_,_ in
    let buffers=UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating:buffer))
    guard buffers.count==1,buffers[0].mNumberChannels==1,buffers[0].mDataByteSize%4==0,let data=buffers[0].mData else{w300_control_stop(control);return}
    _=w300_ring_write(mic,data.assumingMemoryBound(to:Float.self),buffers[0].mDataByteSize/4)
}
let createOut=AudioDeviceCreateIOProcIDWithBlock(&outputIO,output,nil){_,_,_,buffer,_ in
    let buffers=UnsafeMutableAudioBufferListPointer(buffer)
    guard buffers.count==1,buffers[0].mNumberChannels==1,buffers[0].mDataByteSize%4==0,let data=buffers[0].mData else{w300_control_stop(control);return}
    _=w300_ring_read(reply,data.assumingMemoryBound(to:Float.self),buffers[0].mDataByteSize/4)
}
guard createIn==noErr,createOut==noErr,let inputIO=inputIO,let outputIO=outputIO else{
    if let i=inputIO{AudioDeviceDestroyIOProcID(input,i)}
    if let o=outputIO{AudioDeviceDestroyIOProcID(output,o)}
    emit(["event":"create_failed","input":createIn,"output":createOut]);exit(5)
}
signal(SIGPIPE,SIG_IGN)
let oldFlags=fcntl(STDOUT_FILENO,F_GETFL);_ = fcntl(STDOUT_FILENO,F_SETFL,oldFlags|O_NONBLOCK)
let readers=DispatchGroup()
// C atomics protect control; each ring has exactly one producer and consumer.
struct SharedAudio: @unchecked Sendable {
    let mic:OpaquePointer,reply:OpaquePointer,control:OpaquePointer
}
let shared=SharedAudio(mic:mic,reply:reply,control:control)
readers.enter()
DispatchQueue.global(qos:.userInteractive).async { [shared] in
    let control=shared.control,reply=shared.reply
    defer{w300_control_stop(control);readers.leave()}
    while w300_control_stopped(control)==0 {
        guard let header=readExactly(8) else{return}
        let kind=word(header,0),count=word(header,4)
        if kind==2 && count==0{w300_ring_flush(reply);continue}
        guard kind==1,count>0,count<=4096,count%4==0,let payload=readExactly(Int(count)) else{return}
        let n=Int(count)/4
        let values=UnsafeMutablePointer<Float>.allocate(capacity:n)
        defer{values.deallocate()}
        for i in 0..<n {
            let v=Float(bitPattern:word(payload,i*4))
            guard v.isFinite else{return}
            values[i]=max(-0.98,min(0.98,v*Float(outputGain)))
        }
        _=w300_ring_write(reply,values,UInt32(n))
    }
}
readers.enter()
DispatchQueue.global(qos:.userInteractive).async { [shared] in
    let control=shared.control,mic=shared.mic
    let samples=UnsafeMutablePointer<Float>.allocate(capacity:160)
    defer{samples.deallocate();w300_control_stop(control);readers.leave()}
    while w300_control_stopped(control)==0 {
        if w300_ring_available(mic)<160{Thread.sleep(forTimeInterval:0.004);continue}
        _=w300_ring_read(mic,samples,160)
        for i in 0..<160{samples[i]=max(-0.98,min(0.98,samples[i]*Float(inputGain)))}
        var offset=0
        while offset<640 && w300_control_stopped(control)==0 {
            let n=Darwin.write(STDOUT_FILENO,UnsafeRawPointer(samples).advanced(by:offset),640-offset)
            if n>0{offset+=n}
            else if errno==EAGAIN || errno==EINTR{Thread.sleep(forTimeInterval:0.004)}
            else{return}
        }
    }
}
var startDiagnostic:[String:Any] = ["event":"stream_started","rate":8000,"format":"float32-le-mono","frame_samples":160,"input_gain":inputGain,"output_gain":outputGain,"max_buffer_ms":128]
if deviceOutputVolume>=0 {
    var property=address(kAudioDevicePropertyVolumeScalar,kAudioDevicePropertyScopeOutput)
    var settable:DarwinBoolean=false
    startDiagnostic["requested_device_output_volume"]=deviceOutputVolume
    startDiagnostic["device_output_volume_verified"]=false
    if let before=scalarVolume(output,kAudioDevicePropertyScopeOutput),
       AudioObjectIsPropertySettable(output,&property,&settable)==noErr,settable.boolValue {
        startDiagnostic["device_output_volume_before"]=before
        let desired=Float32(deviceOutputVolume)
        // Rewriting the same scalar can still generate a remote volume event.
        let update=setVolumeIfNeeded(before,desired) { value in
            AudioObjectSetPropertyData(output,&property,0,nil,4,&value)
        }
        let result=update.status
        startDiagnostic["device_output_volume_write_skipped"]=(!update.written)
        startDiagnostic["device_output_volume_set_before_stream"]=true
        startDiagnostic["device_output_volume_status"]=result
        for _ in 0..<10 {
            if let actual=scalarVolume(output,kAudioDevicePropertyScopeOutput),abs(actual-desired)<0.001{
                startDiagnostic["device_output_volume_verified"]=result==noErr;break
            }
            RunLoop.current.run(until:Date(timeIntervalSinceNow:0.05))
        }
    }
}
let inputStart=AudioDeviceStart(input,inputIO)
let outputStart=inputStart==noErr ? AudioDeviceStart(output,outputIO) : OSStatus(-1)
startDiagnostic["input"]=inputStart; startDiagnostic["output"]=outputStart
if let value=scalarVolume(output,kAudioDevicePropertyScopeOutput){startDiagnostic["device_output_volume"]=value}
if let value=scalarVolume(input,kAudioDevicePropertyScopeInput){startDiagnostic["device_input_volume"]=value}
emit(startDiagnostic)
let deadline=Date().addingTimeInterval(seconds)
var disappeared=false
if inputStart==noErr && outputStart==noErr {
    while (untilStopped || Date()<deadline) && w300_control_stopped(control)==0 {
        if number(input,kAudioDevicePropertyDeviceIsAlive) != 1 || number(output,kAudioDevicePropertyDeviceIsAlive) != 1{disappeared=true;break}
        RunLoop.current.run(until:Date().addingTimeInterval(0.05))
    }
}
w300_control_stop(control)
let outputStop=AudioDeviceStop(output,outputIO),inputStop=AudioDeviceStop(input,inputIO)
let outputDestroy=AudioDeviceDestroyIOProcID(output,outputIO),inputDestroy=AudioDeviceDestroyIOProcID(input,inputIO)
let after=defaultUIDs()
emit(["event":"stream_finished","device_disappeared":disappeared,"input_stop":inputStop,"output_stop":outputStop,"input_destroy":inputDestroy,"output_destroy":outputDestroy,"defaults_same_UIDs":defaults==after,"mic_dropped_samples":w300_ring_dropped(mic),"reply_dropped_samples":w300_ring_dropped(reply)])
// stdin may still be held open by caller. Never free buffers still referenced
// by its reader. Process exit releases these bounded allocations.
_ = readers.wait(timeout:.now()+0.2)
exit(inputStart==noErr && outputStart==noErr ? 0 : 5)

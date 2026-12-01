import Foundation
import CoreAudio

// A single bounded measurement (8 s, or 16 s for fixed DSP diagnostics) on the paired phone only. No setters for
// default devices, sample rate, or phone registers. An explicit volume lease
// may temporarily raise only the paired target, with a durable restore journal.
// Device callbacks
// only copy to fixed storage / fill bounded buffers; no file IO in callbacks.
// API contract: https://developer.apple.com/documentation/coreaudio/audiodeviceioblock
func addr(_ selector: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
}
func uint(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector) -> UInt32 {
    var a = addr(selector), x: UInt32 = 0, n: UInt32 = 4
    _ = AudioObjectGetPropertyData(id, &a, 0, nil, &n, &x); return x
}
func uid(_ id: AudioObjectID) -> String {
    var a = addr(kAudioDevicePropertyDeviceUID), x: Unmanaged<CFString>?
    var n = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(id, &a, 0, nil, &n, &x) == noErr else { return "" }
    return x?.takeRetainedValue() as String? ?? ""
}
func format(_ id: AudioObjectID, _ scope: AudioObjectPropertyScope) -> AudioStreamBasicDescription? {
    var a = addr(kAudioDevicePropertyStreamFormat, scope), x = AudioStreamBasicDescription()
    var n = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
    guard AudioObjectGetPropertyData(id, &a, 0, nil, &n, &x) == noErr else { return nil }
    guard x.mFormatID == kAudioFormatLinearPCM, x.mFormatFlags & kAudioFormatFlagIsFloat != 0,
          x.mFormatFlags & kAudioFormatFlagIsBigEndian == 0, x.mBitsPerChannel == 32,
          x.mChannelsPerFrame == 1, x.mBytesPerFrame == 4, x.mSampleRate == 8000 else { return nil }
    return x
}
// Read only: absent controls are reported as absent, never as volume0/muted.
func levelControls(_ id: AudioObjectID, _ scope: AudioObjectPropertyScope) -> [[String: Any]] {
    var rows = [[String: Any]]()
    for channel in [UInt32(0), UInt32(1)] {
        for (name, selector, isFloat) in [
            ("volume_scalar", kAudioDevicePropertyVolumeScalar, true),
            ("volume_decibels", kAudioDevicePropertyVolumeDecibels, true),
            ("mute", kAudioDevicePropertyMute, false)] {
            var a = AudioObjectPropertyAddress(mSelector:selector, mScope:scope, mElement:channel)
            let present = AudioObjectHasProperty(id, &a)
            var row: [String: Any] = ["control":name, "channel":channel, "present":present]
            if present {
                var n: UInt32 = 4
                if isFloat {
                    var value: Float32 = 0
                    let status = AudioObjectGetPropertyData(id, &a, 0, nil, &n, &value)
                    row["status"] = status
                    if status == noErr && n == 4 && value.isFinite { row["value"] = value }
                } else {
                    var value: UInt32 = 0
                    let status = AudioObjectGetPropertyData(id, &a, 0, nil, &n, &value)
                    row["status"] = status
                    if status == noErr && n == 4 { row["value"] = value }
                }
            }
            rows.append(row)
        }
    }
    return rows
}
func emit(_ row: [String: Any]) {
    let d = try! JSONSerialization.data(withJSONObject: row, options: [.sortedKeys])
    print(String(data: d, encoding: .utf8)!); fflush(stdout)
}
struct SavedVolume: Codable {
    let uid: String
    let direction: String
    let value: Float
}
struct VolumeJournal: Codable {
    let version: Int
    let phase: String
    let desired: Float
    let entries: [SavedVolume]
}
final class VolumeLease {
    let entries: [SavedVolume]
    let read: (SavedVolume) -> Float?
    let write: (SavedVolume, Float) -> Bool
    let journal: (String) -> Bool
    init(_ entries: [SavedVolume], read: @escaping (SavedVolume)->Float?,
         write: @escaping (SavedVolume, Float)->Bool, journal: @escaping (String)->Bool) {
        self.entries=entries; self.read=read; self.write=write; self.journal=journal
    }
    func same(_ a: Float?, _ b: Float) -> Bool {
        guard let a=a, a.isFinite else { return false }
        return abs(a-b)<0.0001
    }
    func apply() -> Bool {
        guard journal("prepared") else { return false }
        for entry in entries {
            guard same(read(entry), entry.value) else { _=restore(); return false }
            guard write(entry, 1), same(read(entry), 1) else { _=restore(); return false }
        }
        guard journal("applied") else { _=restore(); return false }
        return true
    }
    func restore() -> Bool {
        var ok=true
        for entry in entries.reversed() {
            let now=read(entry)
            if same(now, entry.value) { continue }
            // Preserve an intervening user change rather than overwrite it.
            guard same(now, 1) else { ok=false; continue }
            if !write(entry, entry.value) || !same(read(entry), entry.value) { ok=false }
        }
        return journal(ok ? "restored" : "restore_incomplete") && ok
    }
}
func volumeLeaseSelfTest() {
    let entries=[SavedVolume(uid:"test-input",direction:"input",value:0.5),
                 SavedVolume(uid:"test-output",direction:"output",value:0.25)]
    for failure in ["none","journal","second_write","concurrent","readback"] {
        var values:[String:Float]=["input":0.5,"output":0.25]
        var calls=0
        let lease=VolumeLease(entries, read:{ e in values[e.direction] }, write:{ e,v in
            calls += 1
            if failure=="second_write" && e.direction=="output" && v==1 { return false }
            if failure=="readback" && e.direction=="output" && v==1 { return true }
            values[e.direction]=v; return true
        }, journal:{ _ in failure != "journal" })
        let applied=lease.apply()
        if failure=="journal" { precondition(!applied && calls==0) }
        else if failure=="second_write" || failure=="readback" {
            precondition(!applied && values["input"]==0.5 && values["output"]==0.25)
        } else if failure=="concurrent" {
            precondition(applied);values["input"]=0.7
            precondition(!lease.restore() && values["input"]==0.7 && values["output"]==0.25)
        } else {
            precondition(applied && values["input"]==1 && values["output"]==1)
            precondition(lease.restore() && values["input"]==0.5 && values["output"]==0.25)
        }
    }
}
let rate = 8000, capacity = 160000
let duration: TimeInterval = CommandLine.arguments.contains("--diagnostic-window") ? 16 : 8
func burstTone(_ index: Int) -> Float {
    // Three 150 ms bursts, 523 Hz, peak -36.5 dBFS, 10 ms raised-cosine ramps.
    guard index < 8 * rate else { return 0 }
    let second = index / rate, local = index % rate
    guard [2, 4, 6].contains(second), local < 1200 else { return 0 }
    let ramp = min(1.0, Double(min(local, 1199-local)) / 80.0)
    return Float(0.015 * 0.5 * (1 - cos(Double.pi * ramp)) * sin(2 * Double.pi * 523 * Double(index) / Double(rate)))
}
// Continuous quiet stimulus for a bounded digital FIFO loopback window.
func continuousTone(_ index: Int) -> Float {
    let start = rate / 4, end = 7 * rate
    guard index >= start && index < end else { return 0 }
    let ramp = min(1.0, Double(min(index-start,end-1-index)) / 80.0)
    return Float(0.015 * 0.5 * (1-cos(Double.pi*ramp)) * sin(2*Double.pi*523*Double(index)/Double(rate)))
}
let continuous = CommandLine.arguments.contains("--continuous-tone")
func tone(_ index: Int) -> Float { continuous ? continuousTone(index) : burstTone(index) }
var captureFile: String?
if let i = CommandLine.arguments.firstIndex(of:"--capture-file") {
    guard i+1 < CommandLine.arguments.count else { exit(7) }
    let file = CommandLine.arguments[i+1]
    guard file.hasPrefix("/"), !FileManager.default.fileExists(atPath:file) else { exit(7) }
    captureFile=file
}
if CommandLine.arguments.contains("--self-test") {
    volumeLeaseSelfTest()
    let samples = (0..<(8*rate)).map(burstTone)
    precondition(samples.allSatisfy { $0.isFinite && abs($0) <= 0.015001 })
    precondition(samples[0..<rate].allSatisfy { $0 == 0 } && samples[(7*rate)...].allSatisfy { $0 == 0 })
    precondition(burstTone(8*rate) == 0 && samples.contains { abs($0) > 0.014 })
    let full = (0..<(8*rate)).map(continuousTone)
    precondition(full.allSatisfy { $0.isFinite && abs($0) <= 0.015001 })
    precondition(full[0..<(rate/4)].allSatisfy { $0 == 0 } && full[(7*rate)...].allSatisfy { $0 == 0 })
    precondition(full.contains { abs($0) > 0.014 })
    emit(["event":"self_test", "passed":true, "hardware_used":false, "samples":samples.count]); exit(0)
}
let target = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "build/bluetooth/target.json"))) as! [String: Any]
func normalized(_ s: String) -> String { s.lowercased().filter { $0.isHexDigit } }
let peer = normalized(target["address"] as! String)
let system = AudioObjectID(kAudioObjectSystemObject)
let defaults = [uint(system,kAudioHardwarePropertyDefaultInputDevice), uint(system,kAudioHardwarePropertyDefaultOutputDevice)]
var a = addr(kAudioHardwarePropertyDevices), n: UInt32 = 0
guard AudioObjectGetPropertyDataSize(system, &a, 0, nil, &n) == noErr else { exit(2) }
var devices = [AudioObjectID](repeating:0,count:Int(n)/4)
guard AudioObjectGetPropertyData(system, &a, 0, nil, &n, &devices) == noErr else { exit(2) }
func selected(_ suffix: String) -> [AudioObjectID] {
    devices.filter { id in
        let name = uid(id).lowercased()
        return name.hasSuffix(suffix) && normalized(String(name.dropLast(suffix.count))) == peer && uint(id,kAudioDevicePropertyTransportType) == kAudioDeviceTransportTypeBluetooth
    }
}
let inputs = selected(":input"), outputs = selected(":output")
guard inputs.count == 1, outputs.count == 1, inputs[0] != outputs[0],
      format(inputs[0],kAudioDevicePropertyScopeInput) != nil,
      format(outputs[0],kAudioDevicePropertyScopeOutput) != nil else {
    emit(["event":"target_not_ready", "inputs":inputs.count, "outputs":outputs.count]); exit(3)
}
emit(["event":"target_ready", "rate":rate, "channels":1, "defaults":defaults,
      "input_controls":levelControls(inputs[0], kAudioDevicePropertyScopeInput),
      "output_controls":levelControls(outputs[0], kAudioDevicePropertyScopeOutput)])
func volumeID(_ entry: SavedVolume) -> AudioObjectID? {
    let id = entry.direction=="input" ? inputs[0] : outputs[0]
    guard ["input","output"].contains(entry.direction), uid(id)==entry.uid else { return nil }
    return id
}
func volumeRead(_ entry: SavedVolume) -> Float? {
    guard let id=volumeID(entry) else { return nil }
    var a=addr(kAudioDevicePropertyVolumeScalar, entry.direction=="input" ? kAudioDevicePropertyScopeInput : kAudioDevicePropertyScopeOutput)
    var value:Float32=0, n:UInt32=4
    guard AudioObjectGetPropertyData(id,&a,0,nil,&n,&value)==noErr,
          n==4, value.isFinite, value>=0, value<=1 else { return nil }
    return value
}
func volumeWrite(_ entry: SavedVolume, _ value: Float) -> Bool {
    guard let id=volumeID(entry), value.isFinite, value>=0, value<=1 else { return false }
    var a=addr(kAudioDevicePropertyVolumeScalar, entry.direction=="input" ? kAudioDevicePropertyScopeInput : kAudioDevicePropertyScopeOutput)
    var settable:DarwinBoolean=false
    guard AudioObjectIsPropertySettable(id,&a,&settable)==noErr, settable.boolValue else { return false }
    var desired=value
    let status=AudioObjectSetPropertyData(id,&a,0,nil,4,&desired)
    // Device notifications can be asynchronous. Only wait for readback; no resend.
    for _ in 0..<5 {
        if let actual=volumeRead(entry), abs(actual-value)<0.0001 { break }
        Thread.sleep(forTimeInterval:0.02)
    }
    return status==noErr
}
func makeVolumeLease(_ path:String, _ entries:[SavedVolume]) -> VolumeLease {
    VolumeLease(entries,read:volumeRead,write:volumeWrite,journal:{ phase in
        do {
            let record=VolumeJournal(version:1,phase:phase,desired:1,entries:entries)
            try JSONEncoder().encode(record).write(to:URL(fileURLWithPath:path),options:.atomic)
            return true
        } catch { emit(["event":"volume_journal_failed","error":String(describing:error)]); return false }
    })
}
func journalPath(_ flag:String) -> String? {
    guard let i=CommandLine.arguments.firstIndex(of:flag), i+1<CommandLine.arguments.count else { return nil }
    let p=URL(fileURLWithPath:CommandLine.arguments[i+1]).standardizedFileURL
    let dir=URL(fileURLWithPath:FileManager.default.currentDirectoryPath).appendingPathComponent("reports").standardizedFileURL
    guard p.deletingLastPathComponent().path==dir.path, p.lastPathComponent.hasPrefix("coreaudio-sco-"),p.pathExtension=="json" else { return nil }
    return p.path
}
if CommandLine.arguments.contains("--restore-volume-state-file") {
    guard let p=journalPath("--restore-volume-state-file"),
          let data=try? Data(contentsOf:URL(fileURLWithPath:p)),
          let record=try? JSONDecoder().decode(VolumeJournal.self,from:data),
          record.version==1, record.desired==1, record.entries.count==2,
          Set(record.entries.map{$0.direction})==Set(["input","output"]),
          record.entries.allSatisfy({ volumeID($0) != nil && $0.value.isFinite && $0.value>=0 && $0.value<=1 }) else { exit(8) }
    let restored=makeVolumeLease(p,record.entries).restore()
    emit(["event":"volume_recovery","restored":restored]);exit(restored ? 0 : 8)
}
var volumeLease:VolumeLease?
if CommandLine.arguments.contains("--unity-volume") {
    guard CommandLine.arguments.contains("--measure"),
          let p=journalPath("--volume-state-file"), !FileManager.default.fileExists(atPath:p) else { exit(8) }
    var saved=[SavedVolume]()
    for (id,direction) in [(inputs[0],"input"),(outputs[0],"output")] {
        let entry=SavedVolume(uid:uid(id),direction:direction,value:0)
        guard let value=volumeRead(entry) else { exit(8) }
        saved.append(SavedVolume(uid:entry.uid,direction:direction,value:value))
    }
    volumeLease=makeVolumeLease(p,saved)
}
guard CommandLine.arguments.contains("--measure") else { exit(0) }
let outputTone = CommandLine.arguments.contains("--tone") || continuous
let capture = UnsafeMutablePointer<Float>.allocate(capacity:capacity)
capture.initialize(repeating:0,count:capacity)
var captured = 0, generated = 0, inputCycles = 0, outputCycles = 0, invalidBuffers = 0
var inputIO: AudioDeviceIOProcID?, outputIO: AudioDeviceIOProcID?
let inDevice = inputs[0], outDevice = outputs[0]
let inputCreate = AudioDeviceCreateIOProcIDWithBlock(&inputIO,inDevice,nil) { _, input, _, _, _ in
    inputCycles += 1
    let b = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating:input))
    guard b.count == 1, b[0].mNumberChannels == 1, b[0].mDataByteSize % 4 == 0, let data = b[0].mData else { invalidBuffers += 1; return }
    let count = min(Int(b[0].mDataByteSize)/4, capacity-captured)
    if count > 0 { capture.advanced(by:captured).update(from:data.assumingMemoryBound(to:Float.self),count:count); captured += count }
}
guard inputCreate == noErr, let inputID = inputIO else { emit(["event":"input_create_failed","status":inputCreate]); exit(4) }
let outputCreate = AudioDeviceCreateIOProcIDWithBlock(&outputIO,outDevice,nil) { _, _, _, output, _ in
    outputCycles += 1
    let b = UnsafeMutableAudioBufferListPointer(output)
    for buffer in b { if let data = buffer.mData { memset(data,0,Int(buffer.mDataByteSize)) } }
    guard b.count == 1, b[0].mNumberChannels == 1, b[0].mDataByteSize % 4 == 0, let data = b[0].mData else { return }
    let count = Int(b[0].mDataByteSize)/4, f = data.assumingMemoryBound(to:Float.self)
    if outputTone { for j in 0..<count { f[j] = tone(generated+j) } }
    generated += count
}
guard outputCreate == noErr, let outputID = outputIO else {
    _ = AudioDeviceDestroyIOProcID(inDevice,inputID);emit(["event":"output_create_failed","status":outputCreate]);exit(5)
}
if let lease=volumeLease, !lease.apply() {
    _=AudioDeviceDestroyIOProcID(outDevice,outputID);_=AudioDeviceDestroyIOProcID(inDevice,inputID)
    emit(["event":"volume_apply_failed"]);exit(8)
}
let inputStart = AudioDeviceStart(inDevice,inputID)
let outputStart = inputStart == noErr ? AudioDeviceStart(outDevice,outputID) : OSStatus(-1)
emit(["event":"io_start", "input":inputStart, "output":outputStart, "tone":outputTone, "duration_seconds":duration,
      "input_controls":levelControls(inDevice, kAudioDevicePropertyScopeInput),
      "output_controls":levelControls(outDevice, kAudioDevicePropertyScopeOutput)])
if inputStart == noErr && outputStart == noErr { RunLoop.current.run(until:Date(timeIntervalSinceNow:duration)) }
let outputStop = outputStart == noErr ? AudioDeviceStop(outDevice,outputID) : 0
let inputStop = inputStart == noErr ? AudioDeviceStop(inDevice,inputID) : 0
let outputDestroy = AudioDeviceDestroyIOProcID(outDevice,outputID)
let inputDestroy = AudioDeviceDestroyIOProcID(inDevice,inputID)
let volumeRestored=volumeLease?.restore() ?? true
emit(["event":"volume_cleanup","requested":volumeLease != nil,"restored":volumeRestored,
      "input_controls":levelControls(inDevice,kAudioDevicePropertyScopeInput),
      "output_controls":levelControls(outDevice,kAudioDevicePropertyScopeOutput)])
let samples = Array(UnsafeBufferPointer(start:capture,count:captured))
capture.deinitialize(count:capacity);capture.deallocate()
var windows = [[String:Any]]()
for start in stride(from:0,to:captured,by:rate/2) {
    let part = samples[start..<min(captured,start+rate/2)], finite = part.filter { $0.isFinite }
    let energy = finite.reduce(0.0) { $0 + Double($1)*Double($1) }
    windows.append(["start_sample":start,"samples":part.count,"rms":sqrt(energy/Double(max(1,finite.count))),"peak":finite.map { abs($0) }.max() ?? 0,"nonzero":finite.filter { $0 != 0 }.count,"invalid":part.count-finite.count])
}
if let file = captureFile {
    do { try samples.withUnsafeBytes { try Data($0).write(to:URL(fileURLWithPath:file),options:.withoutOverwriting) } }
    catch { emit(["event":"capture_write_failed","error":String(describing:error)]);exit(7) }
}
let after = [uint(system,kAudioHardwarePropertyDefaultInputDevice), uint(system,kAudioHardwarePropertyDefaultOutputDevice)]
emit(["event":"finished", "captured_samples":captured,"generated_samples":generated,"input_cycles":inputCycles,"output_cycles":outputCycles,"invalid_buffers":invalidBuffers,
      "input_stop":inputStop,"output_stop":outputStop,"input_destroy":inputDestroy,"output_destroy":outputDestroy,"defaults_unchanged":defaults == after,
      "volume_restored":volumeRestored,"input_saved":captureFile != nil,"capture_file":captureFile ?? "","sample_format":"float32-le-mono-8000","continuous_tone":continuous,"windows":windows,"duplex_sound_verified":false])
exit(volumeRestored && inputStart == 0 && outputStart == 0 && captured > 0 && inputStop == 0 && outputStop == 0 && inputDestroy == 0 && outputDestroy == 0 ? 0 : 6)

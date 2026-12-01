import Foundation
import CoreAudio

// Bounded, explicitly selected device. Never changes system audio defaults,
// never records input, and supplies only the already-zeroed output buffers.
// --output-volume explicitly changes only this paired device's output scalar.
func address(_ selector: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
}
func uint(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector) -> UInt32 {
    var a = address(selector), value: UInt32 = 0, size: UInt32 = 4
    _ = AudioObjectGetPropertyData(id, &a, 0, nil, &size, &value)
    return value
}
func string(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector) -> String {
    var a = address(selector), value: Unmanaged<CFString>?
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(id, &a, 0, nil, &size, &value) == noErr else { return "" }
    return value?.takeRetainedValue() as String? ?? ""
}
func emit(_ data: [String: Any]) {
    let bytes = try! JSONSerialization.data(withJSONObject: data, options: [.sortedKeys])
    print(String(data: bytes, encoding: .utf8)!); fflush(stdout)
}
let target = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "build/bluetooth/target.json"))) as! [String: Any]
func normalized(_ text: String) -> String { text.lowercased().filter { $0.isHexDigit } }
let peer = normalized(target["address"] as! String)
let system = AudioObjectID(kAudioObjectSystemObject)
let defaults = [uint(system, kAudioHardwarePropertyDefaultInputDevice), uint(system, kAudioHardwarePropertyDefaultOutputDevice)]
var a = address(kAudioHardwarePropertyDevices), size: UInt32 = 0
guard AudioObjectGetPropertyDataSize(system, &a, 0, nil, &size) == noErr else { exit(2) }
var devices = [AudioObjectID](repeating: 0, count: Int(size)/4)
guard AudioObjectGetPropertyData(system, &a, 0, nil, &size, &devices) == noErr else { exit(2) }
let matches = devices.filter {
    let uid = string($0, kAudioDevicePropertyDeviceUID)
    return uid.lowercased().hasSuffix(":output") && normalized(String(uid.dropLast(7))) == peer
}
emit(["event": "target_devices", "count": matches.count, "defaults": defaults])
if matches.count != 1 {
    emit(["event": "inventory", "devices": devices.map { id -> [String: Any] in
        let uid = string(id, kAudioDevicePropertyDeviceUID)
        return ["id": id, "transport": uint(id, kAudioDevicePropertyTransportType), "uid_length": uid.count,
                "uid_suffix": String(uid.suffix(5)), "target_suffix": normalized(uid).hasPrefix(peer) ? String(uid.dropFirst(17)) : "", "target_prefix": normalized(uid).hasPrefix(peer)]
    }])
}
guard matches.count == 1 else { exit(3) }
let device = matches[0]
guard uint(device, kAudioDevicePropertyTransportType) == kAudioDeviceTransportTypeBluetooth else { exit(4) }
if CommandLine.arguments.contains("--inspect-volume") || CommandLine.arguments.contains("--output-volume") {
    var property=address(kAudioDevicePropertyVolumeScalar,kAudioDevicePropertyScopeOutput)
    func readVolume()->Float32? {
        var value:Float32=0,bytes:UInt32=4
        guard AudioObjectGetPropertyData(device,&property,0,nil,&bytes,&value)==noErr,
              bytes==4,value.isFinite,value>=0,value<=1 else{return nil}
        return value
    }
    guard let before=readVolume() else{emit(["event":"output_volume_unavailable"]);exit(6)}
    if let index=CommandLine.arguments.firstIndex(of:"--output-volume") {
        guard index+1<CommandLine.arguments.count,
              var desired=Float32(CommandLine.arguments[index+1]),desired.isFinite,
              desired>=0,desired<=1 else{emit(["event":"invalid_volume"]);exit(2)}
        var settable:DarwinBoolean=false
        guard AudioObjectIsPropertySettable(device,&property,&settable)==noErr,settable.boolValue else{
            emit(["event":"output_volume_not_settable","before":before]);exit(6)
        }
        let result=AudioObjectSetPropertyData(device,&property,0,nil,4,&desired)
        var actual=readVolume()
        for _ in 0..<10 {
            if let value=actual,abs(value-desired)<0.001{break}
            RunLoop.current.run(until:Date(timeIntervalSinceNow:0.05));actual=readVolume()
        }
        let verified=result==noErr && actual.map{abs($0-desired)<0.001}==true
        emit(["event":"output_volume_set","before":before,"requested":desired,
              "after":actual as Any? ?? NSNull(),"verified":verified,"status":result,
              "input_volume_changed":false,"default_devices_changed":false])
        exit(verified ? 0 : 6)
    }
    emit(["event":"output_volume","value":before]);exit(0)
}
guard CommandLine.arguments.contains("--start-silence") else { exit(0) }
var io: AudioDeviceIOProcID?, cycles = 0
let create = AudioDeviceCreateIOProcIDWithBlock(&io, device, nil) { _, _, _, _, _ in cycles += 1 }
emit(["event": "io_create", "status": create])
guard create == noErr, let io = io else { exit(5) }
let start = AudioDeviceStart(device, io)
emit(["event": "io_start", "status": start])
if start == noErr { RunLoop.current.run(until: Date(timeIntervalSinceNow: 8)) }
let stop = AudioDeviceStop(device, io)
let destroy = AudioDeviceDestroyIOProcID(device, io)
let after = [uint(system, kAudioHardwarePropertyDefaultInputDevice), uint(system, kAudioHardwarePropertyDefaultOutputDevice)]
emit(["event": "io_finished", "stop_status": stop, "destroy_status": destroy, "cycles": cycles, "defaults_unchanged": defaults == after, "input_saved": false, "output": "silence"])

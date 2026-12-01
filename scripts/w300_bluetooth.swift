import Foundation
import IOBluetooth
import CoreBluetooth
import CoreAudio
import AppKit

// Absolute URLs avoid Foundation walking the working directory under
// LaunchServices. Do not chdir into Documents before creating these URLs.
let projectRoot: String = {
    if let i=CommandLine.arguments.firstIndex(of:"--workdir"), i+1<CommandLine.arguments.count {
        return CommandLine.arguments[i+1]
    }
    return FileManager.default.currentDirectoryPath
}()
func projectPath(_ relative: String) -> String { projectRoot+"/"+relative }
func projectURL(_ relative: String) -> URL { URL(fileURLWithPath:projectPath(relative)) }

func emit(_ object: [String: Any]) {
    if let data = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]),
       let text = String(data: data, encoding: .utf8) {
        print(text); fflush(stdout)
        let path = projectPath("build/bluetooth/events.jsonl")
        if !FileManager.default.fileExists(atPath: path) { FileManager.default.createFile(atPath: path, contents: nil, attributes: [.posixPermissions: 0o600]) }
        if let handle = FileHandle(forWritingAtPath: path) { handle.seekToEndOfFile(); handle.write(Data((text+"\n").utf8)); try? handle.close() }
    }
}

final class Permission: NSObject, CBCentralManagerDelegate {
    var updated = false
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        updated = true; emit(["event":"bluetooth_permission", "authorization": CBManager.authorization.rawValue, "state":central.state.rawValue])
    }
}

final class Discovery: NSObject, IOBluetoothDeviceInquiryDelegate {
    var done = false
    var target: IOBluetoothDevice?
    var seen = 0
    var expectedName = "w300"
    func consider(_ device: IOBluetoothDevice) {
        let name = device.name ?? ""
        if device.deviceClassMajor == 2 { emit(["event":"device_seen", "name": name, "major_class":Int(device.deviceClassMajor), "paired":device.isPaired()]) }
        if name.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() == expectedName || (expectedName == "w300" && name.lowercased().contains("w300")) {
            target = device
            emit(["event": "target_found", "name": name, "paired": device.isPaired()])
        }
    }
    func deviceInquiryDeviceFound(_ sender: IOBluetoothDeviceInquiry!, device: IOBluetoothDevice!) {
        seen += 1; consider(device)
    }
    func deviceInquiryDeviceNameUpdated(_ sender: IOBluetoothDeviceInquiry!, device: IOBluetoothDevice!, devicesRemaining: UInt32) {
        consider(device)
    }
    func deviceInquiryComplete(_ sender: IOBluetoothDeviceInquiry!, error: IOReturn, aborted: Bool) {
        emit(["event": "scan_complete", "status": Int(error), "devices_seen": seen]); done = true
    }
}

final class BasebandObserver: NSObject, IOBluetoothDeviceAsyncCallbacks {
    var status: IOReturn?
    func remoteNameRequestComplete(_ device: IOBluetoothDevice!, status: IOReturn) {}
    func sdpQueryComplete(_ device: IOBluetoothDevice!, status: IOReturn) {}
    func connectionComplete(_ device: IOBluetoothDevice!, status: IOReturn) {
        self.status=status
        emit(["event":"native_hf_baseband_complete","status":Int(status)])
    }
}
final class Services: NSObject, IOBluetoothDeviceAsyncCallbacks {
    func remoteNameRequestComplete(_ device: IOBluetoothDevice!, status: IOReturn) {}
    func connectionComplete(_ device: IOBluetoothDevice!, status: IOReturn) {}
    var done = false
    var completionStatus: IOReturn?
    var source = "live_sdp_callback"
    @objc(sdpQueryComplete:status:) func sdpQueryComplete(_ device: IOBluetoothDevice!, status: IOReturn) {
        completionStatus=status
        emit(["event":"sdp_complete", "status":Int(status)])
        let profiles: [(UInt16,String)] = [(0x1101,"SerialPort"),(0x1103,"DialUpNetworking"),(0x1105,"ObjectPush"),(0x1106,"FileTransfer"),(0x1108,"Headset"),(0x1112,"HeadsetAudioGateway"),(0x111e,"Handsfree"),(0x111f,"HandsfreeAudioGateway"),(0x110a,"AudioSource"),(0x110b,"AudioSink"),(0x1115,"PANU"),(0x1124,"HID")]
        var records = [[String:Any]]()
        for case let service as IOBluetoothSDPServiceRecord in device.services ?? [] {
            var channel: BluetoothRFCOMMChannelID = 0
            var psm: BluetoothL2CAPPSM = 0
            // UUID search also matches profile descriptors. It does not prove
            // an HF service: an AG record may contain the HF profile UUID.
            var record: [String:Any] = ["name":service.getServiceName() ?? "",
                "uuid_matches_any_attribute":profiles.filter { service.matchesUUID16($0.0) }.map { $0.1 }]
            if let name=service.getAttributeDataElement(0x0100)?.getStringValue() {record["primary_name"]=name}
            if let classes=service.getAttributeDataElement(0x0001) {record["service_classes"]=String(describing:classes)}
            if service.getRFCOMMChannelID(&channel) == kIOReturnSuccess { record["rfcomm_channel"] = Int(channel) }
            if service.getL2CAPPSM(&psm) == kIOReturnSuccess { record["l2cap_psm"] = Int(psm) }
            records.append(record)
        }
        emit(["event":"services", "records":records])
        if let data = try? JSONSerialization.data(withJSONObject:["status":Int(status),"source":source,"records":records],options:[.prettyPrinted,.sortedKeys]) {
            try? data.write(to:projectURL("reports/bluetooth-services.json"),options:.atomic)
        }
        done = true
    }
}

final class Pairing: NSObject, IOBluetoothDevicePairDelegate {
    var done=false
    var pin=""
    func devicePairingPINCodeRequest(_ sender: Any!) {
        guard let pair=sender as? IOBluetoothDevicePair else { return }
        var code=BluetoothPINCode()
        let bytes=Array(pin.utf8)
        withUnsafeMutableBytes(of:&code) { buffer in buffer.initializeMemory(as:UInt8.self,repeating:0); buffer.copyBytes(from:bytes) }
        pair.replyPINCode(bytes.count,pinCode:&code)
        emit(["event":"enter_pin_on_phone","pin":pin])
    }
    func devicePairingUserConfirmationRequest(_ sender: Any!, numericValue: BluetoothNumericValue) {
        emit(["event":"confirmation_required","number":Int(numericValue)])
    }
    func devicePairingFinished(_ sender: Any!, error: IOReturn) {
        emit(["event":"pairing_finished","status":Int(error)]);done=true
    }
}

enum LinkError: Error { case failed(String) }

func audioDeviceIDs() -> [AudioDeviceID] {
    var property=AudioObjectPropertyAddress(mSelector:kAudioHardwarePropertyDevices,mScope:kAudioObjectPropertyScopeGlobal,mElement:kAudioObjectPropertyElementMain)
    var size:UInt32=0
    guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject),&property,0,nil,&size)==noErr else { return [] }
    var ids=[AudioDeviceID](repeating:0,count:Int(size)/MemoryLayout<AudioDeviceID>.size)
    let status=ids.withUnsafeMutableBytes { AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject),&property,0,nil,&size,$0.baseAddress!) }
    return status==noErr ? ids:[]
}

func audioDescription(_ id: AudioDeviceID) -> [String:Any] {
    var description:[String:Any]=["device_id":id]
    for (scope,label) in [(kAudioDevicePropertyScopeInput,"input"),(kAudioDevicePropertyScopeOutput,"output")] {
        var property=AudioObjectPropertyAddress(mSelector:kAudioDevicePropertyStreams,mScope:scope,mElement:kAudioObjectPropertyElementMain)
        var size:UInt32=0
        if AudioObjectGetPropertyDataSize(id,&property,0,nil,&size)==noErr { description[label+"_streams"]=Int(size)/MemoryLayout<AudioStreamID>.size }
    }
    var property=AudioObjectPropertyAddress(mSelector:kAudioDevicePropertyNominalSampleRate,mScope:kAudioObjectPropertyScopeGlobal,mElement:kAudioObjectPropertyElementMain)
    var rate:Float64=0;var size=UInt32(MemoryLayout<Float64>.size)
    if AudioObjectGetPropertyData(id,&property,0,nil,&size,&rate)==noErr { description["sample_rate"]=rate }
    return description
}

final class HeadsetProbe: NSObject, IOBluetoothHandsFreeDeviceDelegate {
    var connectedStatus:Int?
    var scoStatus:Int?
    var callDetected=false
    func handsFree(_ device: IOBluetoothHandsFree!, connected status: NSNumber!) {
        connectedStatus=status.intValue;emit(["event":"hfp_connected","status":status.intValue])
    }
    func handsFree(_ device: IOBluetoothHandsFree!, disconnected status: NSNumber!) {
        emit(["event":"hfp_disconnected","status":status.intValue])
    }
    func handsFree(_ device: IOBluetoothHandsFree!, scoConnectionOpened status: NSNumber!) {
        scoStatus=status.intValue;emit(["event":"sco_opened","status":status.intValue])
    }
    func handsFree(_ device: IOBluetoothHandsFree!, scoConnectionClosed status: NSNumber!) {
        emit(["event":"sco_closed","status":status.intValue])
    }
    func handsFree(_ device: IOBluetoothHandsFreeDevice!, isCallActive active: NSNumber!) {
        if active.intValue != 0 { callDetected=true }
    }
    func handsFree(_ device: IOBluetoothHandsFreeDevice!, callSetupMode mode: NSNumber!) {
        if mode.intValue != 0 { callDetected=true }
    }
    func handsFree(_ device: IOBluetoothHandsFreeDevice!, callHoldState state: NSNumber!) {
        if state.intValue != 0 { callDetected=true }
    }
    func handsFree(_ device: IOBluetoothHandsFreeDevice!, incomingCallFrom number: String!) {
        callDetected=true // Do not store or print caller identifiers.
    }
}

func probeSCO(_ device: IOBluetoothDevice) throws {
    var report:[String:Any]=["status":"starting","flash_writes":false,"cellular_call_started":false,"audio_capture_started":false,"audio_playback_started":false,"mac_role":"Hands-Free unit","phone_role":"Audio Gateway"]
    let baseline=Set(audioDeviceIDs())
    let observer=HeadsetProbe()
    guard device.isPaired(),device.isHandsFreeAudioGateway,
          let hf=IOBluetoothHandsFreeDevice(device:device,delegate:observer) else { throw LinkError.failed("Paired phone with HFP Audio Gateway required") }
    hf.supportedFeatures=0 // Narrowband CVSD; no voice dial, caller ID or call control features.
    defer {
        hf.disconnectSCO();hf.disconnect()
        spin(until:{!hf.isConnected && !hf.isSCOConnected()},seconds:5)
        report["hfp_disconnected"] = !hf.isConnected
        report["sco_disconnected"] = !hf.isSCOConnected()
        if let data=try? JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys]) {
            try? data.write(to:projectURL("reports/bluetooth-sco-probe.json"),options:.atomic)
        }
        emit(report)
    }
    hf.connect()
    spin(until:{observer.connectedStatus != nil || hf.isConnected || observer.callDetected},seconds:30)
    report["hfp_connected"]=hf.isConnected
    report["hfp_callback_status"]=observer.connectedStatus ?? -1
    report["remote_features"]=hf.deviceSupportedFeatures
    guard hf.isConnected else { report["status"]="hfp_connection_failed";return }
    let indicators=[IOBluetoothHandsFreeIndicatorCall,IOBluetoothHandsFreeIndicatorCallSetup,IOBluetoothHandsFreeIndicatorCallHeld].map{hf.indicator($0)}
    guard !observer.callDetected && indicators.allSatisfy({$0<=0}) else { report["status"]="stopped_for_existing_call";return }
    hf.connectSCO()
    spin(until:{observer.scoStatus != nil || hf.isSCOConnected() || observer.callDetected},seconds:20)
    report["sco_connected"]=hf.isSCOConnected()
    report["sco_callback_status"]=observer.scoStatus ?? -1
    if observer.callDetected { report["status"]="stopped_for_call";return }
    if hf.isSCOConnected() { spin(until:{observer.callDetected},seconds:2) }
    report["new_coreaudio_devices"]=audioDeviceIDs().filter{!baseline.contains($0)}.map{audioDescription($0)}
    report["status"]=hf.isSCOConnected() ? "sco_link_opened_audio_route_unverified":"sco_connection_failed"
}

final class SerialLink: NSObject, IOBluetoothRFCOMMChannelDelegate {
    var channel: IOBluetoothRFCOMMChannel?
    var opened=false
    var openStatus: IOReturn = kIOReturnError
    var response=""
    var closed=false
    func rfcommChannelOpenComplete(_ rfcommChannel: IOBluetoothRFCOMMChannel!, status error: IOReturn) {
        channel=rfcommChannel;openStatus=error;opened=true
        emit(["event":"rfcomm_open","status":Int(error),"mtu":Int(rfcommChannel.getMTU())])
    }
    func rfcommChannelData(_ rfcommChannel: IOBluetoothRFCOMMChannel!, data dataPointer: UnsafeMutableRawPointer!, length dataLength: Int) {
        if response.utf8.count+dataLength>8192 { closed=true;return }
        response += String(decoding:Data(bytes:dataPointer,count:dataLength),as:UTF8.self)
    }
    func rfcommChannelClosed(_ rfcommChannel: IOBluetoothRFCOMMChannel!) { closed=true }
    func query(_ command: String) throws -> String {
        let fixed=["AT","AT+CGMI","AT+CGMR"]
        let numeric=command.range(of:"^AT\\*ECODEX=[0-9](,[0-9]{1,5})*$",options:.regularExpression) != nil
        guard command.utf8.count<256 && (fixed.contains(command) || numeric), !closed, let channel=channel else { throw LinkError.failed("Invalid or closed command") }
        response=""
        var bytes=Array((command+"\r").utf8)
        let status=bytes.withUnsafeMutableBytes { channel.writeSync($0.baseAddress,length:UInt16($0.count)) }
        guard status==kIOReturnSuccess else { throw LinkError.failed("RFCOMM write failed: \(status)") }
        spin(until:{self.closed || self.response.contains("\r\nOK\r\n") || self.response.contains("\r\nERROR\r\n")},seconds:8)
        guard !closed && response.contains("\r\nOK\r\n") else { throw LinkError.failed("No OK reply: \(response)") }
        return response
    }
    func command(_ values: [UInt32]) throws -> String {
        let raw=try query("AT*ECODEX="+values.map(String.init).joined(separator:","))
        guard let line=raw.components(separatedBy:.newlines).first(where:{$0.hasPrefix("+ERAM:")}) else { throw LinkError.failed("No resident reply") }
        return line
    }
    func request(_ values: [UInt32], sid: UInt32) throws -> (UInt32,UInt32) {
        let queued=try command(values)
        guard queued.hasPrefix("+ERAM:Q,"), let seq=UInt32(queued.split(separator:",").last!,radix:16) else { throw LinkError.failed("No queue acknowledgement") }
        let deadline=Date().addingTimeInterval(8)
        while Date()<deadline {
            Thread.sleep(forTimeInterval:0.025)
            let reply=try command([7,sid,seq]);if reply=="+ERAM:B" { continue }
            let parts=reply.split(separator:",")
            guard parts.count==3,parts[0]=="+ERAM:R",parts[1]=="00000000",let value=UInt32(parts[2],radix:16) else { throw LinkError.failed("Resident rejected request: \(reply)") }
            return (seq,value)
        }
        throw LinkError.failed("Resident queue timed out")
    }
}

func spin(until finished: () -> Bool, seconds: Double) {
    let deadline = Date().addingTimeInterval(seconds)
    while !finished() && Date() < deadline { _ = RunLoop.current.run(mode:.default,before:Date().addingTimeInterval(0.05)) }
}

// Connect only to the explicitly selected RAM worker channel. This sends
// inert echo payloads, no AT commands, OBEX files or audio requests.
func probeNativeEcho(_ device: IOBluetoothDevice) throws {
    guard device.isPaired(), let i=CommandLine.arguments.firstIndex(of:"--channel"),
          i+1<CommandLine.arguments.count, let n=UInt8(CommandLine.arguments[i+1]), n>0 && n<=30
    else { throw LinkError.failed("Paired phone and explicit channel required") }
    let link=SerialLink();let wasConnected=device.isConnected()
    var report:[String:Any]=["status":"started","channel":Int(n),"transport":"native RFCOMM DTE","audio":false,"SCO":false]
    var exchanges=[[String:Any]]()
    do {
        let status=device.openRFCOMMChannelAsync(&link.channel,withChannelID:n,delegate:link)
        guard status==kIOReturnSuccess else { throw LinkError.failed("Open rejected: \(status)") }
        spin(until:{link.opened || link.closed},seconds:20)
        guard link.opened && !link.closed && link.openStatus==kIOReturnSuccess else { throw LinkError.failed("Native channel did not open") }
        for count in [11,110,128,256] {
            let expected=String(repeating:"C",count:count-1)+"\r"
            link.response="";var bytes=Array(expected.utf8);let start=Date()
            let written=bytes.withUnsafeMutableBytes { link.channel!.writeSync($0.baseAddress,length:UInt16($0.count)) }
            guard written==kIOReturnSuccess else { throw LinkError.failed("Echo write failed") }
            spin(until:{link.closed || link.response.utf8.count>=count},seconds:5)
            guard !link.closed && link.response==expected else { throw LinkError.failed("Echo mismatch: sent \(count), received \(link.response.utf8.count)") }
            exchanges.append(["bytes":count,"round_trip_ms":Date().timeIntervalSince(start)*1000])
        }
        report["status"]="completed"
    } catch {report["status"]="failed";report["error"]=String(describing:error)}
    _ = link.channel?.close();spin(until:{link.closed},seconds:2)
    if !wasConnected {device.closeConnection()}
    report["exchanges"]=exchanges;report["close_requested"]=true
    let stamp=Int(Date().timeIntervalSince1970)
    try JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys]).write(to:projectURL("reports/bluetooth-native-echo-\(stamp).json"),options:.atomic)
    emit(report)
}

final class GatewayObserver: NSObject, IOBluetoothHandsFreeDelegate {
    var connectedStatus:Int?
    func handsFree(_ device: IOBluetoothHandsFree!, connected status: NSNumber!) {
        connectedStatus=status.intValue
        emit(["event":"mac_ag_connected","status":status.intValue])
    }
    func handsFree(_ device: IOBluetoothHandsFree!, disconnected status: NSNumber!) {
        emit(["event":"mac_ag_disconnected","status":status.intValue])
    }
}
final class TestAudioGateway: IOBluetoothHandsFreeAudioGateway {
    var commands=[String]()
    override func process(atCommand command: String!) {
        let line=(command ?? "").trimmingCharacters(in:.whitespacesAndNewlines)
        let allowed=["AT+BRSF=0","AT+CIND=?","AT+CIND?","AT+CMER=3,0,0,1"]
        guard commands.count<32,allowed.contains(line) else {
            sendResponse("ERROR",withOK:false);return
        }
        commands.append(line);emit(["event":"mac_ag_command","command":line])
        super.process(atCommand:command)
    }
}
func probeNativeGateway(_ device: IOBluetoothDevice) throws {
    var report:[String:Any]=["status":"started","Mac_role":"AudioGateway","phone_role":"HandsFree","SCO_requested":false,"audio":false]
    let wasConnected=device.isConnected();let discovery=Services()
    defer {if !wasConnected {device.closeConnection()}}
    if !wasConnected {
        let baseband=BasebandObserver()
        let started=device.openConnection(baseband,withPageTimeout:0x2000,authenticationRequired:true)
        emit(["event":"native_hf_baseband_started","status":Int(started)])
        guard started==kIOReturnSuccess else {throw LinkError.failed("Baseband request rejected")}
        spin(until:{baseband.status != nil},seconds:15)
        emit(["event":"native_hf_baseband_result","callback_status":baseband.status.map(Int.init) ?? -1,"connected":device.isConnected()])
        guard baseband.status==kIOReturnSuccess,device.isConnected() else {throw LinkError.failed("Authenticated baseband unavailable")}
    }
    let status=device.performSDPQuery(discovery)
    emit(["event":"native_hf_sdp_started","status":Int(status)])
    guard status==kIOReturnSuccess else {throw LinkError.failed("HF SDP query rejected")}
    spin(until:{discovery.done},seconds:40)
    guard discovery.done,discovery.completionStatus==kIOReturnSuccess else {throw LinkError.failed("Live SDP did not complete successfully")}
    let found=(device.services ?? []).compactMap{$0 as? IOBluetoothSDPServiceRecord}.filter{
        $0.getAttributeDataElement(0x0100)?.getStringValue()=="Codex W300i" &&
        $0.getAttributeDataElement(0x0001)?.containsValue(IOBluetoothSDPUUID(uuid16:0x111e)!)==true
    }
    guard found.count==1 else {throw LinkError.failed("Expected one Codex HF record, found \(found.count)")}
    guard found[0].matchesUUID16(0x111e), !found[0].matchesUUID16(0x111f), !found[0].matchesUUID16(0x1101)
    else {throw LinkError.failed("Codex record still has the wrong Bluetooth profile")}
    var channel:BluetoothRFCOMMChannelID=0
    guard found[0].getRFCOMMChannelID(&channel)==kIOReturnSuccess else {throw LinkError.failed("Missing HF channel")}
    report["channel"]=Int(channel)
    let observer=GatewayObserver()
    guard let ag=TestAudioGateway(device:device,delegate:observer) else {throw LinkError.failed("Mac AG creation failed")}
    ag.supportedFeatures=0
    for (name,maxValue) in [("service",1),("call",1),("callsetup",3),("callheld",2),("signal",5),("roam",1),("battchg",5)] {
        ag.createIndicator(name,min:0,max:Int32(maxValue),currentValue:0)
    }
    ag.connect()
    spin(until:{observer.connectedStatus != nil},seconds:25)
    report["connected"]=ag.isConnected
    report["callback_status"]=observer.connectedStatus ?? -1
    report["commands"]=ag.commands
    report["status"]=ag.isConnected ? "control_connected_audio_unverified":"client_object_not_connected_system_gateway_unobserved"
    ag.disconnect();spin(until:{!ag.isConnected},seconds:3)
    if !wasConnected {device.closeConnection()}
    report["disconnected"] = !ag.isConnected
    let stamp=Int(Date().timeIntervalSince1970)
    try JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys]).write(to:projectURL("reports/bluetooth-native-gateway-\(stamp).json"),options:.atomic)
    emit(report)
}

let output = projectURL("build/bluetooth")
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
if CommandLine.arguments.contains("scan") || CommandLine.arguments.contains("services") || CommandLine.arguments.contains("pair") || CommandLine.arguments.contains("probe") || CommandLine.arguments.contains("benchmark") || CommandLine.arguments.contains("sco") || CommandLine.arguments.contains("native-echo") || CommandLine.arguments.contains("permission") || CommandLine.arguments.contains("native-gateway") || CommandLine.arguments.contains("native-disconnect") {
    let app=NSApplication.shared
    app.setActivationPolicy(.accessory)
    if CBManager.authorization == .notDetermined || CommandLine.arguments.contains("permission") {
        app.activate(ignoringOtherApps:true)
    }
    emit(["event":"permission_before_request","authorization":CBManager.authorization.rawValue])
    let permission = Permission()
    let central = CBCentralManager(delegate: permission, queue: nil)
    spin(until: { permission.updated }, seconds: 45)
    guard CBManager.authorization == .allowedAlways else { emit(["event":"permission_required","authorization":CBManager.authorization.rawValue,"callback_received":permission.updated]); exit(3) }
    withExtendedLifetime(central) {}
    if CommandLine.arguments.contains("permission") {emit(["event":"permission_ready"]);exit(0)}
    if !CommandLine.arguments.contains("scan") {
        let saved = try JSONSerialization.jsonObject(with:Data(contentsOf:output.appendingPathComponent("target.json"))) as! [String:Any]
        guard let address=saved["address"] as? String, let device=IOBluetoothDevice(addressString:address) else { fatalError("Missing selected phone") }
        if CommandLine.arguments.contains("native-disconnect") {
            guard device.isPaired() else {throw LinkError.failed("Selected paired phone required")}
            let status=device.closeConnection()
            spin(until:{!device.isConnected()},seconds:5)
            emit(["event":"native_phone_disconnected","status":Int(status),"connected":device.isConnected()]);exit(0)
        }
        if CommandLine.arguments.contains("native-echo") {try probeNativeEcho(device);exit(0)}
        if CommandLine.arguments.contains("native-gateway") {
            do {try probeNativeGateway(device)}
            catch {emit(["event":"native_gateway_failed","error":String(describing:error)])}
            exit(0)
        }
        if CommandLine.arguments.contains("sco") { try probeSCO(device);exit(0) }
        if CommandLine.arguments.contains("probe") || CommandLine.arguments.contains("benchmark") {
            guard device.isPaired(),let record=device.getServiceRecord(for:IOBluetoothSDPUUID(uuid16:0x1103)) else { fatalError("Paired phone DUN service required") }
            var channelID: BluetoothRFCOMMChannelID=0
            guard record.getRFCOMMChannelID(&channelID)==kIOReturnSuccess else { fatalError("No RFCOMM channel") }
            let link=SerialLink();let wasConnected=device.isConnected()
            defer { _ = link.channel?.close();if !wasConnected { device.closeConnection() } }
            var report:[String:Any]=["status":"started","transport":"Bluetooth RFCOMM","channel":Int(channelID),"flash_writes":false,"obex_used":false]
            do {
                let status=device.openRFCOMMChannelAsync(&link.channel,withChannelID:channelID,delegate:link)
                guard status==kIOReturnSuccess else { throw LinkError.failed("RFCOMM opening failed: \(status)") }
                spin(until:{link.opened},seconds:40)
                guard link.opened && link.openStatus==kIOReturnSuccess else { throw LinkError.failed("RFCOMM channel not opened") }
                for cmd in ["AT","AT+CGMI","AT+CGMR"] {
                    let reply=try link.query(cmd);emit(["event":"at_reply","command":cmd,"response":reply])
                    if cmd=="AT+CGMI" && !reply.contains("Sony Ericsson") { throw LinkError.failed("Wrong manufacturer") }
                    if cmd=="AT+CGMR" && !reply.contains("prgCXC1123260_GENERIC_JE") { throw LinkError.failed("Wrong firmware") }
                }
                let version=try link.command([0]);let state=try link.command([1])
                report["version"]=version;report["state"]=state
                if CommandLine.arguments.contains("benchmark") {
                    let parts=state.split(separator:",")
                    guard version=="+ERAM:3,64,24576",parts.count==8,parts[2]=="00000001",parts[3]=="00000002",parts[4]=="00000065",let sid=UInt32(parts[1],radix:16) else { throw LinkError.failed("Running benchmark module 101 required") }
                    var durations=[Double]();let start=Date()
                    while durations.count<200 && Date().timeIntervalSince(start)<20 {
                        let index=durations.count;let data=(0..<64).map{UInt8((index+$0)&255)}
                        let words=(0..<32).map{UInt32(data[$0*2])*256+UInt32(data[$0*2+1])}
                        let before=Date();let (sequence,count)=try link.request([8,sid,64]+words,sid:sid)
                        let response=try link.command([9,sid,sequence])
                        let expected=(0..<128).map{String(format:"%02x",Int(data[$0&63]^UInt8($0)))}.joined()
                        guard count==128 && response=="+ERAM:D,"+expected else { throw LinkError.failed("Payload mismatch") }
                        durations.append(Date().timeIntervalSince(before))
                    }
                    let elapsed=Date().timeIntervalSince(start);let sorted=durations.sorted()
                    report["exchanges"]=durations.count;report["elapsed_seconds"]=elapsed
                    report["median_ms"]=sorted[sorted.count/2]*1000
                    report["mac_to_phone_bytes_per_second"]=Double(durations.count*64)/elapsed
                    report["phone_to_mac_bytes_per_second"]=Double(durations.count*128)/elapsed
                }
                report["status"]="completed"
            } catch { report["status"]="failed";report["error"]=String(describing:error) }
            let data=try JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys])
            try data.write(to:projectURL("reports/bluetooth-"+(CommandLine.arguments.contains("benchmark") ? "benchmark":"probe")+".json"),options:.atomic)
            emit(report)
            // Return from this scope normally so defer closes only our connection.
        } else {
        if CommandLine.arguments.contains("pair") {
            if device.isPaired() { emit(["event":"already_paired"]);exit(0) }
            guard let index=CommandLine.arguments.firstIndex(of:"--pin"), index+1<CommandLine.arguments.count else { fatalError("PIN required") }
            let delegate=Pairing();delegate.pin=CommandLine.arguments[index+1]
            guard delegate.pin.count==6 && delegate.pin.allSatisfy({$0.isASCII && $0.isNumber}), let pair=IOBluetoothDevicePair(device:device) else { fatalError("Invalid PIN or phone") }
            pair.delegate=delegate
            let status=pair.start();emit(["event":"pairing_started","status":Int(status)])
            if status == kIOReturnSuccess { spin(until:{delegate.done},seconds:120) }
            if !delegate.done { pair.stop();emit(["event":"pairing_timeout"]);exit(5) }
            emit(["event":"pairing_verified","paired":device.isPaired()]);exit(device.isPaired() ? 0:5)
        }
        let delegate=Services();let wasConnected=device.isConnected()
        emit(["event":"device_state","connected":wasConnected,"paired":device.isPaired(),"cached_services":device.services?.count ?? 0])
        if (device.services?.count ?? 0)>0 { delegate.source="macOS_cached_SDP";delegate.sdpQueryComplete(device,status:kIOReturnSuccess);exit(0) }
        let status=device.performSDPQuery(delegate, uuids:[IOBluetoothSDPUUID(uuid16:0x1101)! , IOBluetoothSDPUUID(uuid16:0x1103)!]);emit(["event":"sdp_started","status":Int(status)])
        if status == kIOReturnSuccess { spin(until:{delegate.done},seconds:30) }
        if !wasConnected { device.closeConnection() }
        if !delegate.done { emit(["event":"sdp_failed"]);exit(4) }
        exit(0)
        }
    } else {
    let delegate = Discovery()
    if let index=CommandLine.arguments.firstIndex(of:"--name"), index+1<CommandLine.arguments.count {
        delegate.expectedName=CommandLine.arguments[index+1].trimmingCharacters(in:.whitespacesAndNewlines).lowercased()
    }
    guard let inquiry = IOBluetoothDeviceInquiry(delegate: delegate) else { fatalError("Cannot create Bluetooth inquiry") }
    inquiry.inquiryLength = 16; inquiry.updateNewDeviceNames = true
    let status = inquiry.start(); emit(["event": "scan_started", "status": Int(status)])
    if status == kIOReturnSuccess { spin(until: { delegate.done }, seconds: 25) }
    if !delegate.done { inquiry.stop() }
    if let device = delegate.target, let address = device.addressString {
        let data = try JSONSerialization.data(withJSONObject: ["name": device.name ?? "W300i", "address": address, "discovered_at": Date().timeIntervalSince1970])
        let path = output.appendingPathComponent("target.json")
        try data.write(to: path, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: path.path)
    } else { emit(["event": "target_not_found"]); exit(2) }
    }
} else {
    fputs("Usage: w300-bluetooth scan\n", stderr); exit(1)
}

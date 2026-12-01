import Foundation
import IOBluetooth
import CoreBluetooth
import AppKit

// Local stdin/stdout bridge for the verified resident RAM protocol. It never
// starts an audio device, uses OBEX, or accepts arbitrary modem commands.
func emit(_ value:[String:Any]) {
    if let data=try? JSONSerialization.data(withJSONObject:value,options:[.sortedKeys]) {
        FileHandle.standardOutput.write(data);FileHandle.standardOutput.write(Data([10]))
    }
}
func allowed(_ command:String)->Bool {
    if ["AT","AT+CGMI","AT+CGMR"].contains(command){return true}
    guard command.utf8.count<256,command.range(of:"^AT\\*ECODEX=[0-9](,[0-9]{1,5})*$",options:.regularExpression) != nil else{return false}
    let values=command.dropFirst(10).split(separator:",").compactMap{UInt32($0)}
    guard let op=values.first,values.allSatisfy({$0<=65535}) else{return false}
    if op==0 || op==1{return values.count==1}
    guard values.count>=2,values[1]>0 else{return false}
    if op==2{return values.count==5 && (32...24576).contains(values[2])}
    if op==3{return values.count==36 && values[2]<24576 && (1...64).contains(values[3]) && values[2]+values[3]<=24576}
    if op==8{return values.count==35 && (1...64).contains(values[2])}
    if op==7 || op==9{return values.count==3 && values[2]>0}
    return (4...6).contains(op) && values.count==2
}
func spin(_ predicate:()->Bool,_ seconds:Double){
    let end=Date().addingTimeInterval(seconds)
    while !predicate() && Date()<end{_ = RunLoop.current.run(mode:.default,before:Date().addingTimeInterval(0.025))}
}
enum Failure:Error {case rejected(String)}
final class Permission:NSObject,CBCentralManagerDelegate {
    var updated=false
    func centralManagerDidUpdateState(_ central:CBCentralManager){updated=true}
}
final class Baseband:NSObject,IOBluetoothDeviceAsyncCallbacks {
    var result:IOReturn?
    var sdpResult:IOReturn?
    func remoteNameRequestComplete(_ device:IOBluetoothDevice!,status:IOReturn){}
    @objc(sdpQueryComplete:status:) func sdpQueryComplete(_ device:IOBluetoothDevice!,status:IOReturn){sdpResult=status}
    func connectionComplete(_ device:IOBluetoothDevice!,status:IOReturn){result=status}
}
final class Link:NSObject,IOBluetoothRFCOMMChannelDelegate {
    var channel:IOBluetoothRFCOMMChannel?
    var opened=false,closed=false
    var status:IOReturn=kIOReturnError
    var response=Data()
    func rfcommChannelOpenComplete(_ channel:IOBluetoothRFCOMMChannel!,status:IOReturn){
        self.channel=channel;self.status=status;opened=true
    }
    func rfcommChannelData(_ channel:IOBluetoothRFCOMMChannel!,data pointer:UnsafeMutableRawPointer!,length:Int){
        guard response.count+length<=8192 else{closed=true;return}
        response.append(Data(bytes:pointer,count:length))
    }
    func rfcommChannelClosed(_ channel:IOBluetoothRFCOMMChannel!){closed=true}
    func query(_ command:String)throws->String {
        guard allowed(command),!closed,let channel=channel else{throw Failure.rejected("Invalid command or closed channel")}
        response.removeAll(keepingCapacity:true);var bytes=Array((command+"\r").utf8)
        let result=bytes.withUnsafeMutableBytes{channel.writeSync($0.baseAddress,length:UInt16($0.count))}
        guard result==kIOReturnSuccess else{throw Failure.rejected("RFCOMM write failed")}
        spin({
            let text=String(decoding:self.response,as:UTF8.self)
            return self.closed || text.contains("\r\nOK\r\n") || text.contains("\r\nERROR\r\n")
        },8)
        let text=String(decoding:response,as:UTF8.self)
        // A complete ERROR is a protocol rejection, not an ambiguous timeout.
        // In particular Back may close the RAM screen before a status read.
        guard !closed,(text.contains("\r\nOK\r\n") || text.contains("\r\nERROR\r\n")) else{throw Failure.rejected("AT reply absent; command not retried")}
        return text
    }
}
final class Input {
    private let lock=NSLock()
    private var lines=[Data]()
    private var ended=false
    func next()->(Data?,Bool){lock.lock();defer{lock.unlock()};return (lines.isEmpty ? nil:lines.removeFirst(),ended)}
    func run(){
        DispatchQueue.global(qos:.userInitiated).async {
            defer{self.lock.lock();self.ended=true;self.lines.removeAll();self.lock.unlock()}
            var pending=Data()
            while let chunk=try? FileHandle.standardInput.read(upToCount:4096),!chunk.isEmpty {
                pending.append(chunk);if pending.count>8192{return}
                while let end=pending.firstIndex(of:10){
                    let line=Data(pending[..<end]);pending.removeSubrange(...end)
                    self.lock.lock()
                    if self.lines.count>=8{self.lock.unlock();return}
                    self.lines.append(line);self.lock.unlock()
                }
            }
        }
    }
}
final class GatewaySession:NSObject {
    var phase="idle",error=""
    var discoveryPending=false,recordChecked=false
    var disconnectConfirmed=false
    var gateway:CallGateway?
    var callbackStatus:Int?
    var directSDP:DirectSDP?
    var selectedDevice:IOBluetoothDevice?
    var serviceSnapshot=[[String:Any]]()
    var discoveryStarted:Double=0,servicesUpdated:Double=0
    func status()->[String:Any] {
        if let query=directSDP {
            query.tick()
            if phase=="discovering" && query.done && query.closed {
                discoveryPending=false
                serviceSnapshot=query.records.map{$0.report}
                servicesUpdated=Date().timeIntervalSince1970
                if !query.error.isEmpty {phase="failed";error=query.error}
                else {configureGateway(query.records)}
            } else if phase=="closing" && query.closed {discoveryPending=false}
        }
        if let ag=gateway,["connecting","connected"].contains(phase) {
            if !ag.error.isEmpty {phase="failed";error=ag.error}
            else if ag.rawTransportClosed {phase="disconnected"}
            else if ag.isConnected {phase="connected";callbackStatus=0}
            if ag.actualRFCOMMChannel != 0 && ag.actualRFCOMMChannel != ag.selectedRFCOMMChannel {
                phase="failed";error="HFP channel differs from verified SDP"
            }
        }
        if phase=="closing" && !discoveryPending {
            if disconnectConfirmed {phase="closed"}
            else if let ag=gateway {
                if ag.closeOwnedTransport(){phase="closed"}
            }else{phase="closed"}
        }
        return ["phase":phase,"error":error,"sdp_pending":discoveryPending,
                "record_checked":recordChecked,"object_connected":gateway?.isConnected ?? false,
                "callback_status":callbackStatus ?? -1,"commands":gateway?.commandCount ?? 0,
                "selected_channel":gateway?.selectedRFCOMMChannel ?? 0,
                "configured_channel":gateway?.configuredRFCOMMChannel ?? 0,
                "actual_channel":gateway?.actualRFCOMMChannel ?? 0,
                "transport_close_result":gateway?.transportCloseResult ?? 0,
                "rfcomm_received_bytes":gateway?.receivedRFCOMMBytes ?? 0,
                "rfcomm_closed_callback":gateway?.rawTransportClosed ?? false,
                "discovery_started":discoveryStarted,"services_updated":servicesUpdated,
                "discovery_transport":"direct_l2cap_sdp",
                "discovery_error":directSDP?.error ?? "",
                "discovery_open_status":directSDP?.openStatus ?? -1,
                "discovery_close_status":directSDP?.closeStatus ?? -1,
                "discovery_fragments":directSDP?.exchange.fragments ?? 0,
                "services":serviceSnapshot,
                "audio_proven":false]
    }
    func start(_ device:IOBluetoothDevice)->[String:Any] {
        _=status()
        guard !discoveryPending,["idle","closed"].contains(phase) else {
            var result=status();result["accepted"]=false;return result
        }
        // A cancelled connection may still deliver its delegate callback.
        // Clear identity before starting discovery for the next call; those
        // old callbacks must not advance/fail the new call's state.
        gateway=nil // Previous transport has a close acknowledgement.
        phase="discovering";error="";recordChecked=false;callbackStatus=nil;disconnectConfirmed=false
        serviceSnapshot=[];discoveryStarted=Date().timeIntervalSince1970;servicesUpdated=0
        discoveryPending=true
        selectedDevice=device
        let query=DirectSDP();directSDP=query;query.start(device)
        var report=status();report["accepted"]=true;return report
    }
    func configureGateway(_ allRecords:[SDPRecord]) {
        let records=allRecords.filter{$0.isCodexHF}
        guard records.count==1,let device=selectedDevice else {
            phase="failed";error="Expected one native Codex HandsFree service; candidates=\(records.count), records=\(allRecords.count)";return
        }
        let channel=UInt8(records[0].channel)
        let ag=CallGateway(device:device,channel:channel)
        recordChecked=true;gateway=ag
        phase="connecting";ag.connect()
    }
    func close()->[String:Any] {
        if phase != "closed" && phase != "closing" {
            phase="closing"
            directSDP?.cancel()
        }
        return status()
    }
}
func serve(_ root:String)throws {
    let app=NSApplication.shared;app.setActivationPolicy(.accessory)
    let permission=Permission();let central=CBCentralManager(delegate:permission,queue:nil)
    spin({permission.updated},45)
    if CBManager.authorization == .notDetermined {
        // Initial unauthorized state can precede the user's TCC choice.
        // Keep the app alive while the system permission dialog is pending.
        spin({CBManager.authorization != .notDetermined},45)
    }
    guard CBManager.authorization == .allowedAlways else{throw Failure.rejected("Bluetooth permission required for W300 Control")}
    withExtendedLifetime(central){}
    let raw=try Data(contentsOf:URL(fileURLWithPath:root+"/build/bluetooth/target.json"))
    guard let target=try JSONSerialization.jsonObject(with:raw) as? [String:Any],let address=target["address"] as? String,
          let device=IOBluetoothDevice(addressString:address),device.isPaired() else{throw Failure.rejected("Selected paired phone unavailable")}
    // W300 also advertises Mouse & Keyboard (HID). Prevent macOS from
    // auto-connecting that unrelated profile and making the phone ask to
    // enable remote control. This is scoped to the selected paired phone;
    // keep DUN control and HFP/SCO audio unchanged. Reapply before every ACL.
    guard W300IgnoreRemoteControl(device) else {
        throw Failure.rejected("Cannot submit HID ignore policy for selected phone")
    }
    // openRFCOMMChannelAsync alone failed on a fresh ACL after the first
    // call. Match the explicit authenticated baseband setup that succeeds in
    // the existing diagnostic app. Never close the whole device here: an
    // independently owned profile may still use it.
    if !device.isConnected() {
        let baseband=Baseband()
        let submitted=device.openConnection(baseband,withPageTimeout:0x2000,authenticationRequired:true)
        guard submitted==kIOReturnSuccess else{throw Failure.rejected("Baseband request rejected: \(submitted)")}
        spin({baseband.result != nil},15)
        guard baseband.result==kIOReturnSuccess,device.isConnected() else {
            throw Failure.rejected("Baseband open failed: \(baseband.result ?? kIOReturnError), connected=\(device.isConnected())")
        }
    }
    func dunRecords()->[IOBluetoothSDPServiceRecord] {
        return (device.services ?? []).compactMap{$0 as? IOBluetoothSDPServiceRecord}.filter {
            $0.getAttributeDataElement(0x0001)?.containsValue(IOBluetoothSDPUUID(uuid16:0x1103)!)==true
        }
    }
    if dunRecords().isEmpty {
        let discovery=Baseband()
        let submitted=device.performSDPQuery(discovery)
        guard submitted==kIOReturnSuccess else{throw Failure.rejected("DUN SDP request rejected: \(submitted)")}
        spin({discovery.sdpResult != nil},35)
        guard discovery.sdpResult==kIOReturnSuccess else{throw Failure.rejected("DUN SDP discovery did not complete")}
    }
    let records=dunRecords()
    guard records.count==1 else{throw Failure.rejected("Expected one primary DUN service, found \(records.count)")}
    let service=records[0]
    var id:BluetoothRFCOMMChannelID=0
    guard service.getRFCOMMChannelID(&id)==kIOReturnSuccess else{throw Failure.rejected("DUN channel unavailable")}
    let link=Link();let gateway=GatewaySession()
    // Other profiles (including SCO) may join after this channel opens. Own
    // only RFCOMM; closing the device here could tear down an active call.
    defer{
        _ = gateway.close()
        spin({gateway.status()["phase"] as? String == "closed"},6)
        if let channel=link.channel {
            _ = channel.close()
            // Keep the app/run loop alive for the actual transport callback.
            // Process exit immediately after close can leave bluetoothd's
            // socket registration behind on the current macOS.
            spin({link.closed},6)
            if link.closed {_ = channel.setDelegate(nil);link.channel=nil}
        }
    }
    guard device.openRFCOMMChannelAsync(&link.channel,withChannelID:id,delegate:link)==kIOReturnSuccess else{throw Failure.rejected("RFCOMM open rejected")}
    spin({link.opened || link.closed},40)
    guard link.opened,!link.closed,link.status==kIOReturnSuccess else{
        throw Failure.rejected("RFCOMM open failed: channel=\(id), callback=\(link.status), opened=\(link.opened), closed=\(link.closed), baseband=\(device.isConnected())")
    }
    let input=Input();input.run();emit(["event":"ready","transport":"Bluetooth RFCOMM","audio":false])
    while !link.closed {
        let (line,ended)=input.next();if ended{return}
        if let line=line {
            guard let obj=try JSONSerialization.jsonObject(with:line) as? [String:Any],
                  let id=obj["id"] as? Int,id>0,obj.count==2 else{throw Failure.rejected("Invalid local control request")}
            if let command=obj["command"] as? String,allowed(command) {
                do {emit(["id":id,"response":try link.query(command)])}
                catch{emit(["id":id,"error":String(describing:error)]);return}
            }else if let action=obj["action"] as? String {
                let result:[String:Any]
                switch action {
                case "gateway_start":result=gateway.start(device)
                case "gateway_status":result=gateway.status()
                case "gateway_close":result=gateway.close()
                default:throw Failure.rejected("Invalid gateway action")
                }
                emit(["id":id,"gateway":result])
            }else{throw Failure.rejected("Invalid local control request")}
        }else{_ = RunLoop.current.run(mode:.default,before:Date().addingTimeInterval(0.025))}
    }
    throw Failure.rejected("Bluetooth control channel closed")
}
if CommandLine.arguments.contains("--self-test") {
    precondition(allowed("AT") && allowed("AT*ECODEX=0") && allowed("AT*ECODEX=5,1"))
    precondition(!allowed("ATD123") && !allowed("AT*ECODEX=6,0") && !allowed("AT*ECODEX=5,1\rATD123"))
    emit(["event":"self_test_passed","hardware_access":false]);exit(0)
}
if CommandLine.arguments.contains("--permission-status") {
    emit(["event":"permission_status","authorization":CBManager.authorization.rawValue,
          "allowed":CBManager.authorization == .allowedAlways,"hardware_access":false]);exit(0)
}
guard let i=CommandLine.arguments.firstIndex(of:"--workdir"),i+1<CommandLine.arguments.count else{
    emit(["event":"failed","error":"Absolute --workdir required"]);exit(2)
}
do {try serve(CommandLine.arguments[i+1])}
catch{emit(["event":"failed","error":String(describing:error)]);exit(3)}

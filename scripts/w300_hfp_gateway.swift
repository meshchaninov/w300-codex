import Foundation
import IOBluetooth

// Minimal CVSD AG negotiation for our verified native HF. No cellular calls,
// dialing, arbitrary AT forwarding, voice recognition or unsolicited commands.
struct W300HFPProtocol {
    var step=0,commands=0,pending=[UInt8]()
    var ready:Bool {step==4}
    mutating func receive(_ bytes:[UInt8])throws->[[UInt8]] {
        guard commands<64,bytes.count<=4096 else{throw SDPError.invalid("HFP traffic limit")}
        var responses=[[UInt8]]()
        for byte in bytes {
            if byte==10 {continue}
            if byte==13 {
                if pending.isEmpty{continue}
                let line=String(decoding:pending,as:UTF8.self);pending.removeAll(keepingCapacity:true)
                let expected=["AT+BRSF=0","AT+CIND=?","AT+CIND?","AT+CMER=3,0,0,1"]
                guard step<expected.count,line==expected[step] else{throw SDPError.invalid("Unexpected HFP command/sequence")}
                let body:[String]=["+BRSF: 0", "+CIND: (\"service\",(0,1)),(\"call\",(0,1)),(\"callsetup\",(0-3)),(\"callheld\",(0-2)),(\"signal\",(0-5)),(\"roam\",(0,1)),(\"battchg\",(0-5))", "+CIND: 1,0,0,0,5,0,5", ""]
                let text=body[step].isEmpty ? "\r\nOK\r\n":"\r\n"+body[step]+"\r\n\r\nOK\r\n"
                responses.append(Array(text.utf8));step+=1;commands+=1
            }else{
                guard byte>=32,byte<127,pending.count<128 else{throw SDPError.invalid("HFP framing limit")}
                pending.append(byte)
            }
        }
        return responses
    }
}
final class CallGateway:NSObject,IOBluetoothRFCOMMChannelDelegate {
    let device:IOBluetoothDevice
    let selectedRFCOMMChannel:UInt8
    var channel:IOBluetoothRFCOMMChannel?
    var protocolState=W300HFPProtocol()
    var openStatus:Int?,transportCloseResult=Int32.min
    var rawTransportClosed=false,receivedRFCOMMBytes:UInt64=0
    var error="",submitted=false,closeRequested=false
    var commandCount:Int {protocolState.commands}
    var actualRFCOMMChannel:UInt8 {channel?.getID() ?? 0}
    var configuredRFCOMMChannel:UInt8 {selectedRFCOMMChannel}
    var isConnected:Bool {protocolState.ready && error.isEmpty && !rawTransportClosed && !closeRequested}
    init(device:IOBluetoothDevice,channel:UInt8){self.device=device;selectedRFCOMMChannel=channel}
    func connect(){
        guard !submitted else{return};submitted=true
        let result=device.openRFCOMMChannelAsync(&channel,withChannelID:selectedRFCOMMChannel,delegate:self)
        if result != kIOReturnSuccess {openStatus=Int(result);error="HFP RFCOMM open rejected: \(result)"}
    }
    func closeOwnedTransport()->Bool {
        if rawTransportClosed{return true}
        if closeRequested{return false}
        closeRequested=true
        if let c=channel {transportCloseResult=Int32(c.close())}
        else if !submitted || (openStatus != nil && openStatus != 0){rawTransportClosed=true}
        return rawTransportClosed
    }
    func rfcommChannelOpenComplete(_ c:IOBluetoothRFCOMMChannel!,status:IOReturn){
        channel=c;openStatus=Int(status)
        if status != kIOReturnSuccess{error="HFP RFCOMM open callback: \(status)"}
        if closeRequested && transportCloseResult==Int32.min {transportCloseResult=Int32(c.close())}
    }
    func rfcommChannelClosed(_ c:IOBluetoothRFCOMMChannel!){
        guard c === channel else{return};rawTransportClosed=true
    }
    func rfcommChannelData(_ c:IOBluetoothRFCOMMChannel!,data pointer:UnsafeMutableRawPointer!,length:Int){
        guard c === channel,!closeRequested,error.isEmpty else{return}
        guard length>=0,length<=4096 else{error="HFP packet limit";return}
        receivedRFCOMMBytes+=UInt64(length)
        do {
            let bytes=Array(UnsafeBufferPointer(start:pointer.assumingMemoryBound(to:UInt8.self),count:length))
            let responses=try protocolState.receive(bytes)
            let mtu=Int(c.getMTU())
            guard mtu>0 else{error="HFP negotiated MTU is zero";return}
            for response in responses {
                for start in stride(from:0,to:response.count,by:mtu) {
                    var chunk=Array(response[start..<min(start+mtu,response.count)])
                    let result=chunk.withUnsafeMutableBytes{c.writeSync($0.baseAddress,length:UInt16($0.count))}
                    if result != kIOReturnSuccess{error="HFP response write failed: \(result)";return}
                }
            }
        }catch{self.error="HFP parse failure: \(error)"}
    }
}

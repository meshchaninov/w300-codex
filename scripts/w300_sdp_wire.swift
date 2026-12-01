// Bounded SDP ServiceSearchAttribute exchange (Bluetooth Core, Vol 3, Part B).
// Read-only: no pairing, profile commands, audio, or global cache changes.
import Foundation
import IOBluetooth

enum SDPError:Error {case invalid(String)}
struct SDPValue {
    let type:Int, bytes:[UInt8], children:[SDPValue]
    var number:UInt32? {
        guard (type==1 || type==3),[1,2,4].contains(bytes.count) else{return nil}
        return bytes.reduce(0){($0<<8)|UInt32($1)}
    }
    var uuid:UInt32? {
        guard type==3 else{return nil}
        if [2,4].contains(bytes.count){return number}
        if bytes.count==16 && Array(bytes[4...])==[0,0,0x10,0,0x80,0,0,0x80,0x5f,0x9b,0x34,0xfb] {
            return bytes.prefix(4).reduce(0){($0<<8)|UInt32($1)}
        }
        return nil
    }
    var uuids:Set<UInt32> {var x=Set(children.flatMap{Array($0.uuids)});if let u=uuid{x.insert(u)};return x}
}
struct SDPDecoder {
    let bytes:[UInt8];var offset=0,nodes=0
    mutating func value(_ depth:Int=0)throws->SDPValue {
        guard depth<16,nodes<2048,offset<bytes.count else{throw SDPError.invalid("element bounds")}
        nodes+=1
        let h=Int(bytes[offset]);offset+=1
        let type=h>>3,size=h&7
        var length=0
        if type==0 {guard size==0 else{throw SDPError.invalid("nil size")}}
        else if size<5 {length=1<<size}
        else {
            let n=1<<(size-5)
            guard offset+n<=bytes.count else{throw SDPError.invalid("length truncated")}
            for b in bytes[offset..<offset+n]{length=(length<<8)|Int(b)};offset+=n
        }
        guard length<=8192,offset+length<=bytes.count else{throw SDPError.invalid("payload bounds")}
        let start=offset,end=start+length;var children=[SDPValue]()
        if type==6 || type==7 {
            while offset<end {children.append(try value(depth+1))}
            guard offset==end else{throw SDPError.invalid("sequence boundary")}
        }else{offset=end}
        return SDPValue(type:type,bytes:Array(bytes[start..<end]),children:children)
    }
}
struct SDPRecord {
    let name:String,primaryHF:Bool,hasAG:Bool,hasSPP:Bool,channel:Int
    var isCodexHF:Bool {name=="Codex W300i" && primaryHF && !hasAG && !hasSPP && (1...30).contains(channel)}
    var report:[String:Any] {["name":String(name.prefix(80)),"primary_hf":primaryHF,"matches_ag":hasAG,"matches_spp":hasSPP,"channel":channel]}
}
func decodeSDPRecords(_ bytes:[UInt8])throws->[SDPRecord] {
    guard bytes.count<=8192 else{throw SDPError.invalid("record limit")}
    var decoder=SDPDecoder(bytes:bytes);let top=try decoder.value()
    guard decoder.offset==bytes.count,top.type==6,top.children.count<=32 else{throw SDPError.invalid("record list")}
    return try top.children.map { record in
        guard record.type==6,record.children.count%2==0 else{throw SDPError.invalid("attribute pairs")}
        var attrs=[UInt32:SDPValue]()
        for i in stride(from:0,to:record.children.count,by:2) {
            let id=record.children[i]
            guard id.type==1,id.bytes.count==2,let n=id.number,attrs[n]==nil else{throw SDPError.invalid("attribute id")}
            attrs[n]=record.children[i+1]
        }
        let name=attrs[0x100].flatMap{$0.type==4 ? String(bytes:$0.bytes,encoding:.utf8):nil} ?? ""
        let classes=attrs[1]?.uuids ?? []
        var channels=[Int]()
        for descriptor in attrs[4]?.children ?? [] {
            if descriptor.type==6,descriptor.children.first?.uuid==3 {
                guard descriptor.children.count==2,descriptor.children[1].type==1,
                      descriptor.children[1].bytes.count==1,let c=descriptor.children[1].number else{throw SDPError.invalid("RFCOMM descriptor")}
                channels.append(Int(c))
            }
        }
        return SDPRecord(name:name,primaryHF:classes.contains(0x111e),hasAG:record.uuids.contains(0x111f),
                         hasSPP:record.uuids.contains(0x1101),channel:channels.count==1 ? channels[0]:0)
    }
}
struct SDPExchange {
    var transaction:UInt16=1,fragments=0,complete=false
    var continuation=[UInt8](),attributes=[UInt8]()
    func request()->[UInt8] {
        let p:[UInt8]=[0x35,3,0x19,0x11,0x1e,2,0,0x35,5,0x0a,0,0,0xff,0xff,UInt8(continuation.count)]+continuation
        return [6,UInt8(transaction>>8),UInt8(transaction&255),0,UInt8(p.count)]+p
    }
    mutating func receive(_ packet:[UInt8])throws {
        guard !complete,packet.count>=8,packet[0]==7,
              Int(packet[1])*256+Int(packet[2])==Int(transaction),
              Int(packet[3])*256+Int(packet[4])==packet.count-5 else{throw SDPError.invalid("response header")}
        let n=Int(packet[5])*256+Int(packet[6])
        guard n<=512,packet.count>=8+n else{throw SDPError.invalid("attribute length")}
        let c=Int(packet[7+n])
        guard c<=16,packet.count==8+n+c,fragments<32,attributes.count+n<=8192,
              n>0 || c==0 else{throw SDPError.invalid("continuation bounds")}
        fragments+=1;attributes+=packet[7..<7+n];continuation=Array(packet[(8+n)...])
        complete=c==0;transaction+=1
    }
}
final class DirectSDP:NSObject,IOBluetoothL2CAPChannelDelegate {
    var channel:IOBluetoothL2CAPChannel?
    var exchange=SDPExchange(),records=[SDPRecord]()
    var done=false,closed=false,error="",openStatus:Int?,closeStatus:Int?
    var deadline=Date.distantPast
    func start(_ device:IOBluetoothDevice) {
        deadline=Date().addingTimeInterval(25)
        let status=device.openL2CAPChannelAsync(&channel,withPSM:1,delegate:self)
        if status != kIOReturnSuccess {openStatus=Int(status);finish("SDP L2CAP open rejected: \(status)")}
    }
    func tick(){if !done && Date()>deadline{finish("SDP L2CAP response timeout")}}
    func cancel(){if !done{finish("SDP cancelled")};close()}
    func close(){
        guard closeStatus==nil else{return}
        if let c=channel {let result=c.close();closeStatus=Int(result);if result==kIOReturnSuccess{closed=true}}
        else if openStatus != nil {closed=true}
    }
    func finish(_ failure:String="") {
        if !done {error=failure;done=true};close()
    }
    func send(){
        guard !done,let c=channel else{return}
        var request=exchange.request()
        let status=request.withUnsafeMutableBytes{c.writeSync($0.baseAddress,length:UInt16($0.count))}
        if status != kIOReturnSuccess{finish("SDP write rejected: \(status)")}
    }
    func l2capChannelOpenComplete(_ c:IOBluetoothL2CAPChannel!,status:IOReturn){
        channel=c;openStatus=Int(status)
        if done {close();return}
        if status != kIOReturnSuccess{finish("SDP open callback: \(status)");return}
        send()
    }
    func l2capChannelData(_ c:IOBluetoothL2CAPChannel!,data pointer:UnsafeMutableRawPointer!,length:Int){
        guard !done else{return}
        guard c === channel,length<=1024,length>=0 else{finish("SDP unexpected packet");return}
        do {
            try exchange.receive(Array(UnsafeBufferPointer(start:pointer.assumingMemoryBound(to:UInt8.self),count:length)))
            if exchange.complete {records=try decodeSDPRecords(exchange.attributes);finish()}
            else {send()}
        }catch{finish("SDP decode: \(error)")}
    }
    func l2capChannelClosed(_ c:IOBluetoothL2CAPChannel!){
        guard c === channel else{return};closed=true
        if !done{done=true;error="SDP channel closed before result"}
    }
}

import Foundation
@main struct HFPTests {
    static func rejected(_ bytes:[UInt8]) {
        var p=W300HFPProtocol()
        do {_ = try p.receive(bytes);fatalError("Invalid command accepted") } catch {}
        precondition(!p.ready)
    }
    static func main() throws {
        let commands=["AT+BRSF=0\r","AT+CIND=?\r","AT+CIND?\r","AT+CMER=3,0,0,1\r"]
        var baseline=W300HFPProtocol(), replies=[[UInt8]]()
        for (index,command) in commands.enumerated() {
            let result=try baseline.receive(Array(command.utf8))
            precondition(result.count==1 && baseline.commands==index+1)
            precondition(baseline.ready == (index==3))
            replies+=result
        }
        precondition(String(decoding:replies[0],as:UTF8.self)=="\r\n+BRSF: 0\r\n\r\nOK\r\n")
        precondition(String(decoding:replies[3],as:UTF8.self)=="\r\nOK\r\n")
        let bytes=Array(commands.joined().utf8)
        for split in 0...bytes.count {
            var p=W300HFPProtocol()
            let a=try p.receive(Array(bytes.prefix(split)))
            let b=try p.receive(Array(bytes.dropFirst(split)))
            precondition(a+b==replies && p.ready)
        }
        var fragmented=W300HFPProtocol(), result=[[UInt8]]()
        for byte in bytes {result += try fragmented.receive([byte])}
        precondition(result==replies && fragmented.ready)
        var crlf=W300HFPProtocol()
        let framed="\r\n"+commands.map{$0+"\n"}.joined()+"\r\n"
        let framedReplies=try crlf.receive(Array(framed.utf8))
        precondition(framedReplies==replies)
        for command in ["ATD123\r","AT+CIND?\r","AT+BRSF=1\r","AT+BRSF=0\rAT+BRSF=0\r"] {
            rejected(Array(command.utf8))
        }
        rejected([0]);rejected([255]);rejected(Array(repeating:65,count:129))
        rejected(Array(repeating:13,count:4097))
        do {_ = try baseline.receive(Array("ATD123\r".utf8));fatalError("Dial accepted") } catch {}
        print("HFP tests passed: ordered negotiation, all splits, single bytes, CRLF, bounds, unknown/dial/repeated commands rejected. No hardware.")
        if CommandLine.arguments.contains("--fixtures") {
            let data=try JSONSerialization.data(withJSONObject:replies)
            print(String(decoding:data,as:UTF8.self))
        }
    }
}

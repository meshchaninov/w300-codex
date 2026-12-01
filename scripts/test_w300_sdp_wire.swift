import Foundation
@main struct Tests {
 static func expectError(_ f:()throws->Void){do{try f();fatalError("accepted malformed SDP")}catch{}}
 static func seq(_ bytes:[UInt8])->[UInt8]{[0x35,UInt8(bytes.count)]+bytes}
 static func uuid(_ n:UInt16)->[UInt8]{[0x19,UInt8(n>>8),UInt8(n&255)]}
 static func attr(_ n:UInt16,_ value:[UInt8])->[UInt8]{[9,UInt8(n>>8),UInt8(n&255)]+value}
 static func fixture(_ role:UInt16=0x111e,_ channel:UInt8=9,_ name:String="Codex W300i")->[UInt8]{
  let classes=attr(1,seq(uuid(role)))
  let protocols=attr(4,seq(seq(uuid(0x100))+seq(uuid(3)+[8,channel])))
  let title=attr(0x100,[0x25,UInt8(name.utf8.count)]+Array(name.utf8))
  return seq(seq(classes+protocols+title))
 }
 static func response(_ id:Int,_ bytes:[UInt8],_ cont:[UInt8]=[])->[UInt8]{
  let p=[UInt8(bytes.count>>8),UInt8(bytes.count&255)]+bytes+[UInt8(cont.count)]+cont
  return [7,UInt8(id>>8),UInt8(id&255),UInt8(p.count>>8),UInt8(p.count&255)]+p
 }
 static func main()throws {
  let bytes=fixture();let records=try decodeSDPRecords(bytes)
  precondition(records.count==1 && records[0].isCodexHF && records[0].channel==9)
  for role:UInt16 in [0x111f,0x1101]{let r=try decodeSDPRecords(fixture(role));precondition(!r[0].isCodexHF)}
  let zero=try decodeSDPRecords(fixture(0x111e,0));precondition(!zero[0].isCodexHF)
  let stock=try decodeSDPRecords(fixture(0x111e,9,"Stock"));precondition(!stock[0].isCodexHF)
  var exchange=SDPExchange();precondition(exchange.request()==[6,0,1,0,15,0x35,3,0x19,0x11,0x1e,2,0,0x35,5,0x0a,0,0,0xff,0xff,0])
  try exchange.receive(response(1,Array(bytes.prefix(10)),[1,2]))
  precondition(!exchange.complete && exchange.request().suffix(3)==[2,1,2])
  try exchange.receive(response(2,Array(bytes.dropFirst(10))))
  precondition(exchange.complete && exchange.attributes==bytes)
  expectError {var e=SDPExchange();try e.receive(response(2,bytes))}
  expectError {var e=SDPExchange();try e.receive(response(1,[],[1]))}
  expectError {var e=SDPExchange();var p=response(1,bytes);p[4]&+=1;try e.receive(p)}
  expectError {var e=SDPExchange();try e.receive(response(1,[],Array(repeating:1,count:17)))}
  for n in 0..<bytes.count {expectError {_ = try decodeSDPRecords(Array(bytes.prefix(n)))}}
  expectError {_ = try decodeSDPRecords(bytes+[0])}
  expectError {_ = try decodeSDPRecords(seq(seq(attr(1,seq(uuid(0x111e)))+attr(1,seq(uuid(0x111e))))))}
  print("SDP parser/framing tests passed: HF vs AG/SPP, channel/name, continuation, transaction, length, truncation and duplicate attributes. No hardware.")
 }
}

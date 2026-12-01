import Foundation
print("ready")
fflush(stdout)
if let chunk = try FileHandle.standardInput.read(upToCount: 4096) {
    print("read \(chunk.count)")
    fflush(stdout)
}

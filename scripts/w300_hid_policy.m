#import "w300_hid_policy.h"
BOOL W300RestoreRemoteControlPolicy(IOBluetoothDevice *device) {
    if (!device) return NO;
    // Apple still exports RemoveIgnoredHIDDevice with the legacy C device reference.
    // That public bridge is unavailable in Swift; contain it here instead of
    // casting Objective-C objects to opaque C references.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    IOBluetoothDeviceRef ref = [device getDeviceRef];
#pragma clang diagnostic pop
    if (!ref) return NO;
    IOBluetoothRemoveIgnoredHIDDevice(ref);
    return YES;
}

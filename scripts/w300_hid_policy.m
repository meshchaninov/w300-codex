#import "w300_hid_policy.h"
BOOL W300IgnoreRemoteControl(IOBluetoothDevice *device) {
    if (!device) return NO;
    // Apple still exports IgnoreHIDDevice with the legacy C device reference.
    // That public bridge is unavailable in Swift; contain it here instead of
    // casting Objective-C objects to opaque C references.
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    IOBluetoothDeviceRef ref = [device getDeviceRef];
#pragma clang diagnostic pop
    if (!ref) return NO;
    IOBluetoothIgnoreHIDDevice(ref);
    return YES;
}

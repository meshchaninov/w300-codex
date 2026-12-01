#import <IOBluetooth/IOBluetooth.h>
// Hints to macOS to ignore HID for this device only. No connection is opened.
// YES means the hint was submitted; this void OS API provides no readback.
BOOL W300IgnoreRemoteControl(IOBluetoothDevice *device);

#import <IOBluetooth/IOBluetooth.h>
// Remove the previous experimental HID ignore hint for this device only.
// YES means submitted; the void OS API provides no acknowledgement.
BOOL W300RestoreRemoteControlPolicy(IOBluetoothDevice *device);

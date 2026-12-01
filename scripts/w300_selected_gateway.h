#import <Foundation/Foundation.h>
#ifdef W300_GATEWAY_TEST
#import "w300_gateway_test_base.h"
#define W300GatewayBase W300FakeGateway
#define W300Channel W300FakeChannel
#else
#import <IOBluetooth/IOBluetooth.h>
#define W300GatewayBase IOBluetoothHandsFreeAudioGateway
#define W300Channel IOBluetoothRFCOMMChannel
#endif

// Access only the subclass ivars declared by Apple's installed SDK. No
// process-memory patching, global Bluetooth state or default audio changes.
@interface W300SelectedGateway : W300GatewayBase
- (BOOL)selectRFCOMMChannel:(uint8_t)channel;
// Local subclass override of the installed framework's channel setter.
// connect reads its cached service record and invokes this setter again.
- (void)setDeviceRFCOMMChannelID:(uint8_t)channel;
@property(readonly) uint8_t selectedRFCOMMChannel;
@property(readonly) uint8_t configuredRFCOMMChannel;
@property(readonly) uint8_t actualRFCOMMChannel;
@property(readonly) int transportCloseResult;
@property(readonly) unsigned long long receivedRFCOMMBytes;
@property(readonly) BOOL rawTransportClosed;
- (void)rfcommChannelData:(W300Channel *)channel data:(void *)data length:(size_t)length;
- (void)rfcommChannelClosed:(W300Channel *)channel;
// YES means the delegate reported closure of our owned transport.
// NO is pending/failed, never evidence of closure from !isConnected.
- (BOOL)closeOwnedTransport;
@end

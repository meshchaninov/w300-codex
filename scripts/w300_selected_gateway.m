#import "w300_selected_gateway.h"
#include <limits.h>
#import <objc/runtime.h>
#include <string.h>
#ifndef W300_GATEWAY_TEST
// These delegate methods are implemented by the installed superclass.
@interface IOBluetoothHandsFree (W300DelegateDeclarations)
- (void)rfcommChannelData:(IOBluetoothRFCOMMChannel *)channel data:(void *)data length:(size_t)length;
- (void)rfcommChannelClosed:(IOBluetoothRFCOMMChannel *)channel;
@end
#endif

@implementation W300SelectedGateway {
    uint8_t _selectedChannel;
    W300Channel *_closeAttemptedChannel;
    int _closeResult;
    BOOL _parentDisconnectRequested;
    BOOL _rawClosed;
    unsigned long long _receivedBytes;
}
- (BOOL)selectRFCOMMChannel:(uint8_t)channel {
    if (!channel || channel > 30 || _selectedChannel || _rfcommChannel) return NO;
#ifndef W300_GATEWAY_TEST
    // This is an undocumented setter on the installed framework, not a
    // global method replacement. The current implementation is a byte store
    // to the SDK-declared ivar. Refuse an ABI change instead of guessing.
    Method setter = class_getInstanceMethod([IOBluetoothHandsFree class],
                                           @selector(setDeviceRFCOMMChannelID:));
    if (!setter || method_getNumberOfArguments(setter) != 3) return NO;
    char *arg = method_copyArgumentType(setter, 2);
    char *result = method_copyReturnType(setter);
    BOOL compatible = arg && result && !strcmp(arg, "C") && !strcmp(result, "v");
    free(arg); free(result);
    if (!compatible) return NO;
#endif
    _selectedChannel = channel;
    _deviceRFCOMMChannelID = channel;
    _closeResult = INT_MIN;
    return YES;
}
- (void)setDeviceRFCOMMChannelID:(uint8_t)channel {
    _deviceRFCOMMChannelID = _selectedChannel ? _selectedChannel : channel;
}
- (uint8_t)selectedRFCOMMChannel { return _selectedChannel; }
- (uint8_t)configuredRFCOMMChannel { return _deviceRFCOMMChannelID; }
- (uint8_t)actualRFCOMMChannel { return _rfcommChannel ? [_rfcommChannel getChannelID] : 0; }
- (int)transportCloseResult { return _closeResult; }
- (unsigned long long)receivedRFCOMMBytes { return _receivedBytes; }
- (BOOL)rawTransportClosed { return _rawClosed; }
- (void)rfcommChannelData:(W300Channel *)channel data:(void *)data length:(size_t)length {
    if (channel == _rfcommChannel) _receivedBytes += length;
    [super rfcommChannelData:channel data:data length:length];
}
- (void)rfcommChannelClosed:(W300Channel *)channel {
    if (channel && (channel == _rfcommChannel || channel == _closeAttemptedChannel)) _rawClosed = YES;
    [super rfcommChannelClosed:channel];
}
- (BOOL)closeOwnedTransport {
    if (_rawClosed) return YES;
    if (_parentDisconnectRequested) return NO; // Wait for delegate completion.
    if ([self isConnected]) {
        _parentDisconnectRequested = YES;
        [self disconnect];
        return NO;
    }
    // The superclass disconnect contract only covers an established service
    // level connection. RFCOMM may already be open while HFP is negotiating.
    W300Channel *channel = _rfcommChannel;
    if (!channel) return NO;
    if (_closeAttemptedChannel)
        return NO; // Accepted close is not the closure callback.
    _closeAttemptedChannel = channel; // Retain through the close acknowledgement.
    _closeResult = [channel closeChannel];
    return _rawClosed;
}
@end

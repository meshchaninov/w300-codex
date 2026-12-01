#import "w300_selected_gateway.h"
#include <assert.h>
@implementation W300FakeChannel
- (int)closeChannel { self.closeCalls++; return self.closeResult; }
- (uint8_t)getChannelID { return self.channelID; }
@end
@implementation W300FakeGateway
- (BOOL)isConnected { return self.connected; }
- (void)disconnect { self.disconnectCalls++; }
- (void)attachFakeChannel:(W300FakeChannel *)channel { _rfcommChannel = channel; }
- (void)rfcommChannelData:(W300FakeChannel *)channel data:(void *)data length:(size_t)length {}
- (void)rfcommChannelClosed:(W300FakeChannel *)channel {}
@end
int main(void) { @autoreleasepool {
    W300SelectedGateway *g = [W300SelectedGateway new];
    assert(![g selectRFCOMMChannel:0] && ![g selectRFCOMMChannel:31]);
    assert([g selectRFCOMMChannel:9]);
    assert(g.selectedRFCOMMChannel == 9 && g.configuredRFCOMMChannel == 9);
    [g setDeviceRFCOMMChannelID:0]; // connect's absent cached record
    assert(g.configuredRFCOMMChannel == 9);
    [g setDeviceRFCOMMChannelID:4]; // stock phone AG must not replace HF
    assert(g.configuredRFCOMMChannel == 9);
    assert(![g selectRFCOMMChannel:4]);
    assert(![g closeOwnedTransport]); // Opening, not closed.
    W300FakeChannel *c = [W300FakeChannel new]; c.channelID = 9;
    [g attachFakeChannel:c];
    assert(g.actualRFCOMMChannel == 9);
    [g rfcommChannelData:c data:NULL length:10];assert(g.receivedRFCOMMBytes==10);
    assert(![g closeOwnedTransport] && ![g closeOwnedTransport]);
    assert(c.closeCalls == 1 && g.disconnectCalls == 0);
    [g rfcommChannelClosed:c];assert([g closeOwnedTransport] && g.rawTransportClosed);
    W300SelectedGateway *failed = [W300SelectedGateway new];
    assert([failed selectRFCOMMChannel:3]);
    W300FakeChannel *bad = [W300FakeChannel new]; bad.closeResult = -1;
    [failed attachFakeChannel:bad];
    assert(![failed closeOwnedTransport] && ![failed closeOwnedTransport]);
    assert(bad.closeCalls == 1 && failed.transportCloseResult == -1);
    W300SelectedGateway *active = [W300SelectedGateway new];
    assert([active selectRFCOMMChannel:3]); active.connected = YES;
    [active attachFakeChannel:[W300FakeChannel new]];
    assert(![active closeOwnedTransport]); active.connected = NO;
    assert(![active closeOwnedTransport]); // Must await disconnected callback.
    assert(active.disconnectCalls == 1);
    puts("Gateway transport tests passed: channel pinning, pending open, explicit close, failed close, callback wait. No hardware.");
} return 0; }

#import <Foundation/Foundation.h>
#include <stdint.h>
@interface W300FakeChannel : NSObject
@property int closeResult;
@property int closeCalls;
@property uint8_t channelID;
- (int)closeChannel;
- (uint8_t)getChannelID;
@end
@interface W300FakeGateway : NSObject {
@protected
    W300FakeChannel *_rfcommChannel;
    uint8_t _deviceRFCOMMChannelID;
}
@property BOOL connected;
@property int disconnectCalls;
- (BOOL)isConnected;
- (void)disconnect;
- (void)attachFakeChannel:(W300FakeChannel *)channel;
- (void)rfcommChannelData:(W300FakeChannel *)channel data:(void *)data length:(size_t)length;
- (void)rfcommChannelClosed:(W300FakeChannel *)channel;
@end

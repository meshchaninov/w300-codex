#include "bt_native.h"
#define CALL(address, type) ((type)(address))
typedef struct { u32 asynchronous, tag; } Request;
typedef struct { u32 service, handle; } Deregister;

static void zero(void *p, u32 n) {
    u8 *b=p;
    while (n--) *b++=0;
}
static u32 le32(const u8 *b) {
    return (u32)b[0] | (u32)b[1]<<8 | (u32)b[2]<<16 | (u32)b[3]<<24;
}
static int address_valid(const BtAddress *peer) {
    u32 i, any=0, all=255;
    if (!peer) return 0;
    for (i=0;i<6;i++) { any|=peer->bytes[i]; all&=peer->bytes[i]; }
    return any && all!=255;
}
int bt_native_matches(void) {
    /* Full MAIN hash is pinned by the build/test tooling as well. These
     * checks prevent calls on a different boot-time firmware image. */
    return *(const volatile u32 *)0x44c077e0==0x1c04b5f2 &&
           *(const volatile u32 *)0x44c07850==0x3e1a &&
           *(const volatile u32 *)0x44c078b8==0x3e1b &&
           *(const volatile u32 *)0x44c06454==0x3df3 &&
           *(const volatile u32 *)0x44c064c8==0x3df1 &&
           *(const volatile u32 *)0x44c06548==0x3e1d &&
           *(const volatile u32 *)0x44c065ac==0x3df4;
}
int bt_service_register(u32 tag, u8 channel) {
    BtServiceConfig config;
    Request request={1,tag};
    if (!tag || channel>30) return BT_BAD_ARGUMENT;
    if (!bt_native_matches()) return BT_WRONG_FIRMWARE;
    zero(&config,sizeof(config));
    config.bytes[0]=33; /* JSR_RFCOMM: uses an independent SPP factory slot. */
    config.bytes[1]=2;  /* Stock diagnostic policy; RF semantics pending. */
    config.bytes[2]=channel; /* Zero asks the stock allocator for a channel. */
    /* Passing a completely initialized 316-byte union avoids the stock
     * Java caller's partial initialization. No stack pointers survive send. */
    return CALL(0x44c077e1,int(*)(const Request*,const BtServiceConfig*,void*,void*))
        (&request,&config,0,0);
}
int bt_service_deregister(u32 tag, u32 owned_handle) {
    Request request={1,tag};
    Deregister config={33,owned_handle};
    if (!tag || !owned_handle || owned_handle==~0u) return BT_BAD_ARGUMENT;
    if (!bt_native_matches()) return BT_WRONG_FIRMWARE;
    return CALL(0x44c0786d,int(*)(const Request*,const Deregister*))(&request,&config);
}
int bt_connection_disconnect(u32 tag,u32 owned_connection){
    Request request={1,tag};
    if(!tag || (owned_connection&0xffff0000)!=0x00220000)return BT_BAD_ARGUMENT;
    if(!bt_native_matches())return BT_WRONG_FIRMWARE;
    return CALL(0x44c06409,int(*)(const Request*,u32))(&request,owned_connection);
}
int bt_service_response(const void *signal, u32 length, u32 expected_tag,
                        BtServiceResponse *out) {
    const u8 *b=signal;
    u32 id;
    if (!b || !out || !expected_tag || length<9) return BT_BAD_ARGUMENT;
    id=le32(b);
    if ((id!=0x3ec8 && id!=0x3ec9) || le32(b+4)!=expected_tag)
        return BT_BAD_ARGUMENT;
    if (id==0x3ec8 && length<20) return BT_BAD_ARGUMENT;
    zero(out,sizeof(*out));
    out->signal=id; out->tag=expected_tag; out->status=b[8];
    if (id==0x3ec8) {
        out->handle=le32(b+12); out->service=b[16]; out->channel=b[18];
    }
    return 0;
}
static int sync_config(BtSyncConfig *config, u16 handle, const BtAddress *peer) {
    u32 i;
    if ((handle!=0xffff && handle>0x0eff) || !address_valid(peer)) return BT_BAD_ARGUMENT;
    /* 4493c92d: FFFF creates by peer address, using its native ACL handle.
     * Otherwise this is an EXISTING synchronous handle, not an ACL handle.
     * Keep stock defaults from 443ceb94; no mSBC/eSCO claim. */
    for (i=0;i<24;i++) config->bytes[i]=((const volatile u8 *)0x443ceb94)[i];
    config->bytes[0]=(u8)handle; config->bytes[1]=(u8)(handle>>8);
    for (i=0;i<6;i++) config->bytes[i+2]=peer->bytes[i];
    return 0;
}
int bt_sync_connect(u32 tag, u16 sync_handle, const BtAddress *peer) {
    Request request={1,tag}; BtSyncConfig config;
    if (!tag || sync_config(&config,sync_handle,peer)) return BT_BAD_ARGUMENT;
    if (!bt_native_matches()) return BT_WRONG_FIRMWARE;
    return CALL(0x44c06461,int(*)(const Request*,const BtSyncConfig*,void*))
        (&request,&config,0);
}
int bt_sync_accept(u32 tag, u16 sync_handle, const BtAddress *peer) {
    Request request={1,tag}; BtSyncConfig config;
    /* This marshals only. 4493ca0d consumes a GLOBAL pending request and
     * does not check its peer. Caller must own that exact pending event;
     * no resident worker currently invokes this binding. */
    if (!tag || sync_config(&config,sync_handle,peer)) return BT_BAD_ARGUMENT;
    if (!bt_native_matches()) return BT_WRONG_FIRMWARE;
    return CALL(0x44c064d5,int(*)(const Request*,u32,const BtSyncConfig*,u32,void*))
        (&request,1,&config,0,0);
}
int bt_sync_disconnect(u32 tag, const BtAddress *peer) {
    Request request={1,tag}; u32 lo,hi;
    if (!tag || !address_valid(peer)) return BT_BAD_ARGUMENT;
    if (!bt_native_matches()) return BT_WRONG_FIRMWARE;
    /* Six-byte by-value address uses r1/r2; reason is r3, not a pointer. */
    lo=le32(peer->bytes); hi=(u32)peer->bytes[4] | (u32)peer->bytes[5]<<8;
    return CALL(0x44c06555,int(*)(const Request*,u32,u32,u32))(&request,lo,hi,0x13);
}
int bt_sync_accept_as(u32 tag,const BtAddress *peer,u32 reply_owner){
    BtSyncConfig config;u8 *p;u32 i;
    if(!tag || !reply_owner || reply_owner==~0u || sync_config(&config,0xffff,peer))return BT_BAD_ARGUMENT;
    if(!bt_native_matches())return BT_WRONG_FIRMWARE;
    p=CALL(0x44c9db55,void*(*)(u32,u32))(40,0x3e1d);
    if(!p)return BT_BAD_ARGUMENT;
    /* Exactly the 40-byte request built by44c064d5. Padding is initialized. */
    for(i=4;i<40;i++)p[i]=0;
    *(u32*)(p+4)=tag;p[8]=1;
    for(i=0;i<24;i++)p[12+i]=config.bytes[i];
    /* OSE send_w_s is also used by the stock event broker to retain sender.
     * This delegates all ACK/CONNECTED/DISCONNECTED delivery to our worker. */
    CALL(0x44c991a1,void(*)(void**,u32,u32))((void**)&p,reply_owner,*(const volatile u32*)0x4c0ba03c);
    return BT_PENDING;
}

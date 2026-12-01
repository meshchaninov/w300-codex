#include "bt_sdp.h"
typedef struct {u32 asynchronous,tag;} Request;
static u32 word(const u8 *p){return p[0]|(u32)p[1]<<8|(u32)p[2]<<16|(u32)p[3]<<24;}

int bt_hf_attribute(u32 index,u8 channel,u16 *attribute,BtSdpValue *v){
    /* Minimal CVSD HF 1.5 candidate; no optional capabilities advertised.
     * IDs and structures: Bluetooth SIG HFP SDP and Assigned Numbers.
     * Keep ServiceClassIDList last, so a partial update isn't discoverable
     * as HF. Caller must remove its whole owned service on failure/cancel.
     * RFCOMM negotiation must be ready BEFORE publishing these attributes. */
    static const u16 ids[6]={0x0004,0x0005,0x0009,0x0311,0x0100,0x0001};
    static const u8 sizes[6]={14,5,10,3,13,8};
    static const u8 data[6][14]={
        {16,12,0x35,3,0x19,0x01,0x00,0x35,5,0x19,0,3,0x08,0},
        {16,3,0x19,0x10,0x02},
        {16,8,0x35,6,0x19,0x11,0x1e,0x09,0x01,0x05},
        {2,0,0},
        {14,11,'C','o','d','e','x',' ','W','3','0','0','i'},
        {16,6,0x19,0x11,0x1e,0x19,0x12,0x03}
    };
    u32 i;
    if(index>=6 || channel<1 || channel>30 || !attribute || !v)return -1;
    for(i=0;i<sizeof(v->bytes);i++)v->bytes[i]=0;
    for(i=0;i<sizes[index];i++)v->bytes[i]=data[index][i];
    if(index==0)v->bytes[13]=channel;
    *attribute=ids[index];return 0;
}
int bt_sdp_set_hf(const BtService *s,u32 tag,u32 index){
    BtSdpValue value;u16 attribute;Request r={1,tag};
    if(!s || s->phase!=BTS_ALLOCATED || s->cancelling || !s->handle ||
       s->handle==~0u || !s->channel || s->channel>30 || !tag || index>=BT_HF_ATTRIBUTES)return -1;
    /* Stock SDP search walks descriptor nodes, not opaque sequence values.
     * SR_ATTRIBUTE_SET alone cannot publish UUID lists: use the same
     * SR_DESCRIPTOR_SET representation as 4493fe30 and 4494fa08/3c. */
    if(index!=4 && index!=5){
        static const u16 ids[8]={4,4,5,9,0,0,1,1};
        static const u16 uuids[8]={0x0100,3,0x1002,0x111e,0,0,0x111e,0x1203};
        u8 uuid[17],descriptor[1504];u32 i;
        for(i=0;i<sizeof(uuid);i++)uuid[i]=0;
        for(i=0;i<sizeof(descriptor);i++)descriptor[i]=0;
        if(*(const volatile u32*)0x44c07da0!=0x1c04b5fb ||
           *(const volatile u32*)0x44c07e00!=0x3e24 ||
           *(const volatile u32*)0x4494a020!=0x3ec5)return -2;
        uuid[0]=11;uuid[1]=(u8)uuids[index];uuid[2]=(u8)(uuids[index]>>8);
        if(index==1){descriptor[0]=1;descriptor[2]=2;descriptor[4]=8;descriptor[5]=(u8)s->channel;}
        if(index==3){descriptor[0]=1;descriptor[2]=3;descriptor[4]=9;descriptor[5]=5;descriptor[6]=1;}
        return ((int(*)(const Request*,u32,u16,const void*,const void*))0x44c07da1)
            (&r,s->handle,ids[index],uuid,descriptor);
    }
    if(bt_hf_attribute(index==4?3:4,(u8)s->channel,&attribute,&value))return -1;
    if(*(const volatile u32*)0x44c07cd0!=0x1c04b5fb ||
       *(const volatile u32*)0x44c07d30!=0x3e22 ||
       *(const volatile u32*)0x44c07d34!=1516 ||
       *(const volatile u32*)0x44949f60!=0x3ec3)return -2;
    return ((int(*)(const Request*,u32,u16,const BtSdpValue*))0x44c07cd1)
        (&r,s->handle,attribute,&value);
}
int bt_sdp_response(const void *signal,u32 size,u32 tag){
    const u8 *p=signal;
    /* Caller must separately authenticate the Bluetooth process sender. */
    if(!p || size!=12 || !tag || (word(p)!=0x3ec3 && word(p)!=0x3ec5) || word(p+4)!=tag)return -1;
    return p[8];
}
int bt_sdp_remove_default(const BtService *s,u32 tag,u32 index){
    static const u16 ids[]={1,4,5};
    Request r={1,tag};
    if(!s || s->phase!=BTS_ALLOCATED || s->cancelling || !s->handle ||
       s->handle==~0u || !tag || index>=3)return -1;
    if(*(const volatile u32*)0x44c07d44!=0x1c04b5f3 ||
       *(const volatile u32*)0x44c07d94!=0x3e23 ||
       *(const volatile u32*)0x44949fc0!=0x3ec4)return -2;
    return ((int(*)(const Request*,u32,u16))0x44c07d45)(&r,s->handle,ids[index]);
}
int bt_sdp_remove_response(const void *signal,u32 size,u32 tag){
    const u8 *p=signal;
    if(!p || size!=12 || !tag || word(p)!=0x3ec4 || word(p+4)!=tag)return -1;
    return p[8];
}

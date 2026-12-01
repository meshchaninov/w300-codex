/* Read-only inventory of the exact R4EA031 Bluetooth registration table.
 * Layout is taken from 449511c8..44951208. No radio/audio APIs are called.
 * Only service ID, slot state and enable flag leave the phone; no peer data.
 */
#include "api.h"
#define WORD(a) (*(volatile const u32 *)(a))
#define BYTE(a) (*(volatile const u8 *)(a))
#define ROOT 0x4c022ef0u
#define COUNT 30u
#define STRIDE 48u
#define OFFSET 36u
#define EXTENT (OFFSET+(COUNT-1)*STRIDE+45u)

__attribute__((section(".text.entry")))
int module_entry(const RamApi *api,void *state,u32 event,void *payload){
    (void)state;
    if(event==RAM_START){
        if(api->version<2)return -1;
        api->title(api->context,L"Bluetooth inventory");
    }else if(event==RAM_MESSAGE){
        RamMessage *m=payload;
        u32 root,i,record;
        if(m->request_size!=1 || m->request[0]!=0)return -1;
        for(i=0;i<104;i++)m->response[i]=0;
        m->response[0]='B';m->response[1]='T';m->response[2]=2;
        m->response[4]=COUNT;m->response_size=104;
        /* Check the instructions that establish this table and its bounds. */
        if(WORD(0x449511c8u)!=0x2100b510u ||
           WORD(0x449511d4u)!=0xd215291eu ||
           WORD(0x449511dcu)!=0x434b2330u ||
           WORD(0x44951208u)!=0x4c022eecu){m->response[3]=1;return 0;}
        root=WORD(ROOT);
        for(i=0;i<4;i++)m->response[100+i]=(u8)(root>>(8*i));
        if(!root){m->response[3]=2;return 0;}
        /* This boot's live root is 4c802438. Admit only its 4 KiB page,
         * not an assumed extension of the entire RAM map. */
        if((root&3u) || !((root>=0x4c000000u && root<=0x4c800000u-EXTENT) ||
                         (root==0x4c802438u && root<=0x4c803000u-EXTENT))){m->response[3]=3;return 0;}
        for(i=0;i<COUNT;i++){
            record=root+OFFSET+i*STRIDE;
            m->response[8+3*i]=BYTE(record);
            m->response[9+3*i]=BYTE(record+12u);
            m->response[10+3*i]=BYTE(record+44u);
        }
        if(WORD(ROOT)!=root){
            for(i=8;i<100;i++)m->response[i]=0;
            m->response[3]=4;
        }
    }else if(event==RAM_STOP){api->title(api->context,L"Bluetooth check finished");}
    return 0;
}

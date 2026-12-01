/* Transport-only RAM diagnostic. No audio, files or firmware writes. */
#include "api.h"
__attribute__((section(".text.entry")))
int module_entry(const RamApi *api, void *state, u32 event, void *payload) {
    (void)state;
    if (event==RAM_START) {
        if (api->version<2) return -1;
        api->title(api->context,L"USB speed test");
    } else if (event==RAM_MESSAGE) {
        RamMessage *m=payload;
        if (m->request_size!=64) return -1;
        for (u32 i=0;i<128;i++) m->response[i]=m->request[i&63]^(u8)i;
        m->response_size=128;
    } else if (event==RAM_STOP) {
        api->title(api->context,L"USB test finished");
    }
    return 0;
}

/* Exact W300 R4EA031. Stateless USB AT channel proof, NOT the voice client.
 * Replaces one unsupported *BINARY? registry entry, preserving sorted order
 * and every existing registry index. No OBEX, GUI, filesystem, audio or heap.
 * AT*ECODEX=0                  -> version/capabilities
 * AT*ECODEX=1,seq,w0,...,w7    -> echo eight 16-bit words (hex, big endian)
 * AT*ECODEX=2,seq              -> 64-byte deterministic downlink pattern
 * All arguments are decimal. No persistent state and no automatic work.
 */
typedef unsigned int u32;
typedef unsigned char u8;
typedef unsigned short u16;

#define PARSE ((u32 (*)(void *,u32 *,u32,u32))0x44926339)
#define AT_END ((u32 (*)(void *))0x44926185)
#define CHANNEL ((u32 (*)(void *))0x449263d5)
#define SEND ((u32 (*)(const char *,u16,u32,u32))0x4492cad9)

const char codex_at_name[] = "*ECODEX=";
static const char digits[] = "0123456789abcdef";

static void hex16(char *out, u32 n) {
    out[0]=digits[(n>>12)&15]; out[1]=digits[(n>>8)&15];
    out[2]=digits[(n>>4)&15]; out[3]=digits[n&15];
}

/* Firmware numeric reader's third argument is a DEFAULT, not a bound.
 * Require actual values (return 1), then apply our own unsigned bounds. */
static int number(void *parser, u32 *n, u32 max) {
    return PARSE(parser,n,0,1)==1 && *n<=max;
}

__attribute__((section(".text.entry")))
u32 codex_at_entry(void *parser, u8 *dispatch_result, u8 *result) {
    u32 op,seq=0,words[8],i,n=0;
    char out[148];
    const char *prefix="+ECODEX:";
    /* Flag-0 registry handlers receive TWO result pointers, not a channel.
     * See stock 4491f32d -> 4491627d. The channel comes from parser+0 -> +24.
     */
    if (!parser || !dispatch_result || !result) return 1;
    *dispatch_result=0;
    *result=4; /* ERROR unless all validation and output succeed. */
    if (!number(parser,&op,2)) return 1;
    if (op) {
        if (!number(parser,&seq,65535)) return 1;
        if (op==1) for(i=0;i<8;i++)
            if (!number(parser,&words[i],65535)) return 1;
    }
    if (!AT_END(*(void **)parser)) return 1;
    for(i=0;prefix[i];i++) out[n++]=prefix[i];
    if (!op) {
        const char *version="1,64,16";
        for(i=0;version[i];i++) out[n++]=version[i];
    } else {
        out[n++]=(char)('0'+op);out[n++]=',';
        hex16(out+n,seq);n+=4;out[n++]=',';
        if(op==1) for(i=0;i<8;i++) {hex16(out+n,words[i]);n+=4;}
        else for(i=0;i<64;i++) {
            u32 byte=(seq+i*73+(i>>2))&255;
            out[n++]=digits[byte>>4];out[n++]=digits[byte&15];
        }
    }
    /* Firmware SEND adds line framing and copies the supplied bytes. */
    if(SEND(out,(u16)n,CHANNEL(parser),16)) *result=0;
    return 2; /* Handled; outer AT engine emits result/OK. */
}

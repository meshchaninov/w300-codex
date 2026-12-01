/* Fixed private slots only; shared on-disk mailbox avoids cross-thread Book pointers. */
#define FOPEN FN(0x4553c701,int(*)(const u16*,const u16*,u32,u32,void*))
#define FSTAT FN(0x4553cf75,int(*)(const u16*,const u16*,void*))
#define FCLOSE FN(0x4553d939,int(*)(int))
#define FREAD FN(0x4553db99,int(*)(int,void*,int))
#define FWRITE FN(0x4553dd7d,int(*)(int,const void*,int))
#define FSEEK FN(0x4553df41,int(*)(int,int,int))
#define LINK_MAGIC 0x32564443u
#define INPUT_MAX 65536u
#define REPLY_MAX 131072u
#define UPLOAD_CHUNK 64u
#define DOWNLOAD_CHUNK 128u
static const u16 audio_dir[]=L"/usb/audio";
static const u16 input_name[]=L"codex-usb-input.amr";
static const u16 reply_name[]=L"codex-usb-reply.mp3";
static const u16 reply_path[]=L"/usb/audio/codex-usb-reply.mp3";
typedef struct {u32 magic,sid,turn,state,size,crc,ms,check;} Link;
enum {LINK_CLOSED=0,LINK_RECORDING=1,LINK_WAITING=2,LINK_PLAYING=3,LINK_ERROR=4};
static u32 crc_step(u32 crc,const u8 *p,u32 n){
    u32 i,j;for(i=0;i<n;i++){crc^=p[i];for(j=0;j<8;j++)crc=(crc>>1)^((0u-(crc&1))&0xedb88320u);}return crc;
}
static inline int file_size(const u16 *dir,const u16 *name){
    int f,n;if(FSTAT(dir,name,0)<0)return -1;
    f=FOPEN(dir,name,1,0x180,0);if(f<0)return -1;
    n=FSEEK(f,0,2);if(FCLOSE(f)<0)return -1;return n;
}
static int file_crc(const u16 *name,u32 limit,u32 *size,u32 *crc){
    u8 data[256];u32 total=0,c=~0u;int n,f;
    if(FSTAT(audio_dir,name,0)<0)return 0;
    f=FOPEN(audio_dir,name,1,0x180,0);
    if(f<0)return 0;
    while((n=FREAD(f,data,sizeof(data)))>0){
        total+=(u32)n;if(total>limit){FCLOSE(f);return 0;}c=crc_step(c,data,(u32)n);
    }
    if(FCLOSE(f)<0 || n<0)return 0;
    *size=total;*crc=~c;return 1;
}

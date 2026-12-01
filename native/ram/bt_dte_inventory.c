#include "api.h"
/* Read-only inventory of the 19 protocol slots accepted by stock callers.
 * No reservation, table writes, service publication or Bluetooth traffic. */
typedef struct {u32 row[19][3];} State;
int module_entry(const RamApi *a,void *state,u32 event,void *data){
 State *s=state;u32 i,j,p;
 if(!a || a->version<3)return -1;
 if(event==RAM_START){
  for(i=0;i<19;i++){
   p=((volatile u32*)0x4c023030)[i];s->row[i][0]=p;
   s->row[i][1]=p>=0x4c000000 && p<0x4d000000 && !(p&3)?*(volatile u32*)p:~0u;
   s->row[i][2]=((volatile u32*)0x4c04e434)[i];
  }
  a->title(a->context,L"BT channel inventory");
 }else if(event==RAM_MESSAGE){
  RamMessage *m=data;u32 start,count;
  if(!m || m->request_size!=1 || m->request[0]>2)return -1;
  start=m->request[0]*8;count=start==16?3:8;
  for(i=0;i<count;i++)for(j=0;j<3;j++)((u32*)m->response)[i*3+j]=s->row[start+i][j];
  m->response_size=count*12;
 }
 return 0;
}

// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Tb321fuBatteryGet.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <limits.h>
static void word(uint8_t *b,uint32_t value) {
    for(unsigned i=0;i<4;++i) b[i]=(uint8_t)(value>>(8*i));
}
int main(void) {
    uint8_t b[25],saved[25];
    const uint8_t props[]={0,2,4,7,0,12,9,15,16,17};
    const int32_t sample[]={4,1,10000,4370123,1,2870,-9271,52,6550000,6321000};
    _Static_assert(sizeof props / sizeof props[0] == TbFields, "update GET property IDs");
    _Static_assert(sizeof sample / sizeof sample[0] == TbFields, "update GET reading fixture");
    Tb321fuBatteryReading record={{0},0};
    for (unsigned i=0;i<65536;i++) {
        memset(b,0xcc,sizeof b);
        unsigned n=tb321fu_battery_get(b,i);
        if(i>=TbFields){assert(n==0 && b[0]==0xcc);continue;}
        assert(n==24 && b[24]==0xcc);
        assert(tb321fu_battery_word(b)==32778u && tb321fu_battery_word(b+4)==1);
        assert(tb321fu_battery_word(b+8)==(i==4?0x32:0x30));
        assert(tb321fu_battery_word(b+12)==0 && tb321fu_battery_word(b+20)==0);
        assert(tb321fu_battery_word(b+16)==props[i]);
        word(b+12,props[i]); word(b+16,(uint32_t)sample[i]); memcpy(saved,b,sizeof b);
        Tb321fuBatteryReading old=record;
        for(unsigned k=0;k<24;++k) assert(!tb321fu_battery_receive(&record,i,b,k));
        assert(!tb321fu_battery_receive(&record,i,b,25));
        for(unsigned k=0;k<16;++k) {
            b[k]^=1;
            assert(!tb321fu_battery_receive(&record,i,b,24));
            memcpy(b,saved,sizeof b);
        }
        for(unsigned j=0;j<TbFields;++j)
            if (i!=j) assert(!tb321fu_battery_receive(&record,j,b,24));
        word(b+20,1);
        assert(tb321fu_battery_receive(&record,i,b,24)==-1);
        assert(!memcmp(&record,&old,sizeof old));
        assert(tb321fu_battery_receive(&record,i,saved,24)==1);
        assert(record.values[i]==sample[i]);
    }
    assert(record.valid == ((1u << TbFields) - 1u));
    for(unsigned bit=0;bit<=4;++bit) {
        record.valid^=1u<<bit; assert(tb321fu_battery_percent(&record)<0); record.valid^=1u<<bit;
    }
    for(int i=-1;i<=10001;++i) {
        record.values[TbCapacity]=i;
        const int percent=tb321fu_battery_percent(&record);
        assert(percent==((i<0||i>10000)?-1:(i+50)/100));
    }
    record.values[TbCapacity]=INT_MAX;assert(tb321fu_battery_percent(&record)<0);
    record.values[TbCapacity]=5050;record.values[TbStatus]=1;record.values[TbOnline]=0;
    assert(tb321fu_battery_percent(&record)<0);
    record.values[TbOnline]=1; assert(tb321fu_battery_percent(&record)==51);
    record.values[TbPresent]=0;assert(tb321fu_battery_percent(&record)<0);
    puts("PASS battery GET only, 65536 selectors, packet integrity, missing fields, 10001 capacities");
}

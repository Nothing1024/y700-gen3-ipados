// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU 1.5.10.184. Fixed non-executable PT_LOAD 20 data pages only.
// Each slot has private storage. Original bytes and gaps remain read-only.
// Initialized data must reproduce the original page, including nonzero bytes.
// Samples 46371275, 91571636, 49549878, 80297723, 54838737, 48822568, 59007724, 22044294, 9877204, 98853844, 83734680, 11724991, 21692458, 59873301, 17379749, 44612110, 86796844, 45580340, 3258638, 95957237, 85088728, 67768559, 83858485, 95440880, 69945046.
#pragma once
#include <stdint.h>
namespace tb_wcn_data20 {
constexpr unsigned page=4096;
#if ((TB321FU_WLFW_WORK20>=8 && TB321FU_WLFW_WORK20<=25) != (TB321FU_WLFW_INIT20==1)) || (TB321FU_WLFW_INIT20 && TB321FU_WLFW_INIT20!=1)
#error WORK20 requires a recorded MISSION layout and slot 507 profile
#endif
#if TB321FU_WLFW_WORK20==25
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x471,0x472,0x473,0x474,0x475,0x476,0x477,0x478,0x507};
#elif TB321FU_WLFW_WORK20==24
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x471,0x472,0x473,0x474,0x475,0x476,0x477,0x507};
#elif TB321FU_WLFW_WORK20==23
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x471,0x472,0x473,0x474,0x475,0x476,0x507};
#elif TB321FU_WLFW_WORK20==22
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x471,0x472,0x473,0x474,0x475,0x507};
#elif TB321FU_WLFW_WORK20==21
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x471,0x472,0x473,0x474,0x507};
#elif TB321FU_WLFW_WORK20==20
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x471,0x472,0x473,0x507};
#elif TB321FU_WLFW_WORK20==19
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x471,0x472,0x507};
#elif TB321FU_WLFW_WORK20==18
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x471,0x507};
#elif TB321FU_WLFW_WORK20==17
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x470,0x507};
#elif TB321FU_WLFW_WORK20==16
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x46f,0x507};
#elif TB321FU_WLFW_WORK20==15
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x46e,0x507};
#elif TB321FU_WLFW_WORK20==14
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x40f,0x411,0x412,0x413,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==13
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x411,0x412,0x413,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==12
constexpr unsigned slots[]={0x3cd,0x3ce,0x3cf,0x3d1,0x408,0x40c,0x40e,0x412,0x413,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==11
constexpr unsigned slots[]={0x3cd,0x3cf,0x3d1,0x408,0x40c,0x40e,0x412,0x413,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==10
constexpr unsigned slots[]={0x3cf,0x3d1,0x408,0x40c,0x40e,0x412,0x413,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==9
constexpr unsigned slots[]={0x3cf,0x3d1,0x408,0x40e,0x412,0x413,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==8
constexpr unsigned slots[]={0x3cf,0x408,0x40e,0x412,0x413,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==7
constexpr unsigned slots[]={0x408,0x40e,0x412,0x413,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==6
constexpr unsigned slots[]={0x408,0x40e,0x412,0x414,0x415,0x507};
#elif TB321FU_WLFW_WORK20==5
constexpr unsigned slots[]={0x408,0x40e,0x412,0x415,0x507};
#elif TB321FU_WLFW_WORK20==4
constexpr unsigned slots[]={0x40e,0x412,0x415,0x507};
#elif TB321FU_WLFW_SLOT507
constexpr unsigned slots[]={0x40e,0x415,0x507};
#else
constexpr unsigned slots[]={0x40e,0x415};
#endif
constexpr unsigned count=sizeof(slots)/sizeof(slots[0]),storage=count*page;
constexpr unsigned bytes=6377536,program=52+20*32;
constexpr uint32_t header[8]={1,0x3bb000,0x1a61000,0x1a61000,0x14f000,0x14f000,0x00100006,page};
constexpr bool valid(){
    if((header[6]&7)!=6 || header[4]!=header[5] || header[1]+header[4]!=0x50a000)return false;
    for(unsigned i=0;i<count;++i)
        if(slots[i]<header[1]/page || slots[i]>=(header[1]+header[4])/page ||
           (i && slots[i]<=slots[i-1]))return false;
    return true;
}
static_assert(valid() && slots[0]==(count>=11?0x3cd:count>=8?0x3cf:count>=5?0x408:0x40e),
              "expected observed non-executable MISSION data pages");
#if TB321FU_WLFW_WORK20==25
static_assert(count==25 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x471 && slots[17]==0x472 &&
              slots[18]==0x473 && slots[19]==0x474 && slots[20]==0x475 && slots[21]==0x476 && slots[22]==0x477 &&
              slots[23]==0x478 && slots[24]==0x507,"three initialized MISSION data pages and twenty-two zero pages");
#elif TB321FU_WLFW_WORK20==24
static_assert(count==24 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x471 && slots[17]==0x472 &&
              slots[18]==0x473 && slots[19]==0x474 && slots[20]==0x475 && slots[21]==0x476 && slots[22]==0x477 &&
              slots[23]==0x507,"three initialized MISSION data pages and twenty-one zero pages");
#elif TB321FU_WLFW_WORK20==23
static_assert(count==23 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x471 && slots[17]==0x472 &&
              slots[18]==0x473 && slots[19]==0x474 && slots[20]==0x475 && slots[21]==0x476 && slots[22]==0x507,"three initialized MISSION data pages and twenty zero pages");
#elif TB321FU_WLFW_WORK20==22
static_assert(count==22 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x471 && slots[17]==0x472 &&
              slots[18]==0x473 && slots[19]==0x474 && slots[20]==0x475 && slots[21]==0x507,"three initialized MISSION data pages and nineteen zero pages");
#elif TB321FU_WLFW_WORK20==21
static_assert(count==21 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x471 && slots[17]==0x472 &&
              slots[18]==0x473 && slots[19]==0x474 && slots[20]==0x507,"three initialized MISSION data pages and eighteen zero pages");
#elif TB321FU_WLFW_WORK20==20
static_assert(count==20 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x471 && slots[17]==0x472 &&
              slots[18]==0x473 && slots[19]==0x507,"three initialized MISSION data pages and seventeen zero pages");
#elif TB321FU_WLFW_WORK20==19
static_assert(count==19 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x471 && slots[17]==0x472 &&
              slots[18]==0x507,"three initialized MISSION data pages and sixteen zero pages");
#elif TB321FU_WLFW_WORK20==18
static_assert(count==18 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x471 && slots[17]==0x507,"three initialized MISSION data pages and fifteen zero pages");
#elif TB321FU_WLFW_WORK20==17
static_assert(count==17 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x470 && slots[16]==0x507,"three initialized MISSION data pages and fourteen zero pages");
#elif TB321FU_WLFW_WORK20==16
static_assert(count==16 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x46f && slots[15]==0x507,"three initialized MISSION data pages and thirteen zero pages");
#elif TB321FU_WLFW_WORK20==15
static_assert(count==15 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x46e &&
              slots[14]==0x507,"three initialized MISSION data pages and twelve zero pages");
#elif TB321FU_WLFW_WORK20==14
static_assert(count==14 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x40f && slots[8]==0x411 &&
              slots[9]==0x412 && slots[10]==0x413 && slots[11]==0x414 && slots[12]==0x415 && slots[13]==0x507,
              "three initialized MISSION data pages and eleven zero pages");
#elif TB321FU_WLFW_WORK20==13
static_assert(count==13 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x411 && slots[8]==0x412 &&
              slots[9]==0x413 && slots[10]==0x414 && slots[11]==0x415 && slots[12]==0x507,
              "three initialized MISSION data pages and ten zero pages");
#elif TB321FU_WLFW_WORK20==12
static_assert(count==12 && slots[0]==0x3cd && slots[1]==0x3ce && slots[2]==0x3cf && slots[3]==0x3d1 &&
              slots[4]==0x408 && slots[5]==0x40c && slots[6]==0x40e && slots[7]==0x412 &&
              slots[8]==0x413 && slots[9]==0x414 && slots[10]==0x415 && slots[11]==0x507,
              "three initialized MISSION data pages and nine zero pages");
#elif TB321FU_WLFW_WORK20==11
static_assert(count==11 && slots[0]==0x3cd && slots[1]==0x3cf && slots[2]==0x3d1 && slots[3]==0x408 &&
              slots[4]==0x40c && slots[5]==0x40e && slots[6]==0x412 && slots[7]==0x413 &&
              slots[8]==0x414 && slots[9]==0x415 && slots[10]==0x507,"two initialized MISSION pages and nine zero pages");
#elif TB321FU_WLFW_WORK20==10
static_assert(count==10 && slots[0]==0x3cf && slots[1]==0x3d1 && slots[2]==0x408 && slots[3]==0x40c &&
              slots[4]==0x40e && slots[5]==0x412 && slots[6]==0x413 && slots[7]==0x414 &&
              slots[8]==0x415 && slots[9]==0x507,"initialized MISSION data and nine zero pages");
#elif TB321FU_WLFW_WORK20==9
static_assert(count==9 && slots[0]==0x3cf && slots[1]==0x3d1 && slots[2]==0x408 && slots[3]==0x40e &&
              slots[4]==0x412 && slots[5]==0x413 && slots[6]==0x414 && slots[7]==0x415 && slots[8]==0x507,
              "dedicated initialized MISSION data and eight zero pages");
#elif TB321FU_WLFW_WORK20==8
static_assert(count==8 && slots[0]==0x3cf && slots[1]==0x408 && slots[2]==0x40e && slots[3]==0x412 &&
              slots[4]==0x413 && slots[5]==0x414 && slots[6]==0x415 && slots[7]==0x507,
              "dedicated initialized MISSION data and seven zero pages");
#elif TB321FU_WLFW_WORK20==7
static_assert(count==7 && slots[0]==0x408 && slots[1]==0x40e && slots[2]==0x412 && slots[3]==0x413 &&
              slots[4]==0x414 && slots[5]==0x415 && slots[6]==0x507,"dedicated seven-page MISSION test");
#elif TB321FU_WLFW_WORK20==6
static_assert(count==6 && slots[1]==0x40e && slots[2]==0x412 && slots[3]==0x414 &&
              slots[4]==0x415 && slots[5]==0x507,"dedicated six-page MISSION test");
#elif TB321FU_WLFW_WORK20==5
static_assert(count==5 && slots[1]==0x40e && slots[2]==0x412 && slots[3]==0x415 && slots[4]==0x507,
              "dedicated five-page MISSION test");
#elif TB321FU_WLFW_WORK20==4
static_assert(count==4 && slots[1]==0x412 && slots[2]==0x415 && slots[3]==0x507,
              "dedicated four-page MISSION test");
#elif TB321FU_WLFW_SLOT507
static_assert(count==3 && slots[1]==0x415 && slots[2]==0x507,"dedicated MISSION third page");
#else
static_assert(count==2 && slots[1]==0x415,"expected only two private data pages");
#endif
inline bool prepare(uint8_t *out,unsigned n,const uint8_t *fw,unsigned size){
    if(!out || !fw || n!=storage || size!=bytes)return false;
    const auto d=reinterpret_cast<uintptr_t>(out),s=reinterpret_cast<uintptr_t>(fw);
    if(d%page || (d>=s ? d-s<bytes : s-d<storage))return false;
    for(unsigned i=0;i<sizeof(header);++i)
        if(fw[program+i]!=uint8_t(header[i/4]>>((i%4)*8)))return false;
    for(auto slot:slots){
#if TB321FU_WLFW_INIT20
        const uint64_t expected=slot==0x3cd ? 0x564f57346b8a2d39ull :
                                slot==0x3ce ? 0x614a229569ef3626ull :
                                slot==0x3cf ? 0xe19b16c5c203d3a4ull : 0;
        if(expected){
            // Local corruption guard in addition to the build-time SHA-256 pins.
            uint64_t fnv=14695981039346656037ull;
            for(unsigned i=0;i<page;++i)fnv=(fnv^fw[slot*page+i])*1099511628211ull;
            if(fnv!=expected)return false;
            continue;
        }
#endif
        for(unsigned i=0;i<page;++i)if(fw[slot*page+i])return false;
    }
#if TB321FU_WLFW_INIT20
    // Validate every input before writing the first output byte.
    for(unsigned i=0;i<count;++i)
        __builtin_memcpy(out+i*page,fw+slots[i]*page,page);
#else
    __builtin_memset(out,0,storage);
#endif
    return true;
}
}

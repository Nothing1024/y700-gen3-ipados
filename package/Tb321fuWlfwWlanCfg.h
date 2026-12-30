// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU / PCI 17cb:1107 / KIWI v2, ZUX 1.5.10.184.
// The normal boot branch sends 0x23 directly after FW_INIT_DONE, never after
// WALTEST. See scripts/check-tb321fu-wlancfg.py for the factory data comparison.
// Pure wire format only. No MMIO, ring updates, address translation or I/O.
#pragma once
#include <stdint.h>

namespace tb_wlfw::wlancfg {
constexpr unsigned transaction=38, page=4096, responseSize=48;
namespace detail {
// pld_wlan_enable passes this top-level QMI string without a terminating NUL.
constexpr char host[]="5.2.1.93C";
// Only the first five words of each 24-byte target entry go on the wire.
// Pipe number, direction, entries, maximum bytes and flags.
constexpr uint32_t target[][5]={
    {0,2,32,2048,0}, {1,1,32,2048,0}, {2,1,32,3520,0},
    {3,2,32,3520,0}, {4,2,256,256,8}, {5,1,0,2048,0},
    {6,3,32,16384,0}, {7,1,32,2048,0}, {8,3,32,16384,0}
};
// Service, direction and pipe. The driver's byte count includes the zero row.
constexpr uint32_t service[][3]={
    {0x104,2,3}, {0x104,1,2}, {0x102,2,3}, {0x102,1,2},
    {0x101,2,3}, {0x101,1,2}, {0x103,2,3}, {0x103,1,2},
    {0x100,2,3}, {0x100,1,2}, {0x001,2,0}, {0x001,1,2},
    {0x300,2,4}, {0x300,1,1}, {0x107,1,7}, {0,0,0}
};
// Device-internal SRNG offsets only. 27 non-CE rings, followed by 9 entries
// from host CE 0, 1, 2, 3, 4 and 7. These are not host physical addresses.
constexpr uint32_t shadowV3[]={
    0xa3b04c,0xa3b054,0xa3b05c,0xa3b064,0xa3b06c,0xa3b074,0xa3b07c,0xa3b084,
    0xa3b08c,0xa3b028,0xa3b020,0xa3b0ac,
    0xa46000,0xa46008,0xa46010,0xa46018,0xa46020,
    0xa370b8,0xa37010,0xa370cc,0xa370d4,0xa370dc,0xa370e4,0xa370ec,0xa370f4,
    0xa370fc,0xa37104,
    0x1b80400,0x1b83400,0x1b8340c,0x1b85400,0x1b8540c,0x1b86400,
    0x1b88400,0x1b8f400,0x1b8f40c
};
constexpr unsigned targetCount=sizeof(target)/sizeof(target[0]);
constexpr unsigned serviceCount=sizeof(service)/sizeof(service[0]);
constexpr unsigned shadowCount=sizeof(shadowV3)/sizeof(shadowV3[0]);
static_assert(targetCount==9 && serviceCount==16 && shadowCount==36 && shadowCount<=38,
              "KIWI target, service or v3 shadow count changed");
} // namespace detail

constexpr unsigned contentSize=3+sizeof(detail::host)-1+4+sizeof(detail::target)
                             +4+sizeof(detail::service)+4+sizeof(detail::shadowV3);
constexpr unsigned frameSize=(32+7+contentSize+3)&~3u;
static_assert(contentSize==540 && contentSize<=1110 && frameSize==580 && frameSize<=page,
              "WLFW WLAN_CFG frame length");

namespace detail {
// Built once at compile time to avoid large automatic objects on the XNU stack.
struct Frame {
    uint8_t data[frameSize]{};
    unsigned used=0;
    constexpr void byte(uint8_t v){data[used++]=v;}
    constexpr void u16(unsigned v){byte(uint8_t(v));byte(uint8_t(v>>8));}
    constexpr void u32(unsigned v){u16(v);u16(v>>16);}
    constexpr void array(uint8_t id,unsigned bytes,uint8_t count){
        byte(id);u16(1+bytes);byte(count);
    }
    constexpr Frame(){
        u32(1);u32(1);u32(1);u32(0x4000);u32(0);u32(7+contentSize);u32(7);u32(1);
        byte(0);u16(transaction);u16(0x23);u16(contentSize);
        byte(0x10);u16(sizeof(host)-1);
        for(unsigned i=0;i<sizeof(host)-1;++i)byte(uint8_t(host[i]));
        array(0x11,sizeof(target),targetCount);
        for(const auto &row:target)for(auto v:row)u32(v);
        array(0x12,sizeof(service),serviceCount);
        for(const auto &row:service)for(auto v:row)u32(v);
        array(0x17,sizeof(shadowV3),shadowCount);
        for(auto v:shadowV3)u32(v);
    }
};
constexpr Frame request{};
static_assert(request.used==32+7+contentSize && request.data[frameSize-1]==0,
              "QRTR length and padding");
} // namespace detail

// Like the BDF and QDSS helpers, the caller supplies one aligned MHI page.
inline bool fillRequest(uint32_t *dst,unsigned txn,unsigned available=page){
    if(!dst || (uintptr_t(dst)&3) || txn!=transaction || available<page)return false;
    auto *b=reinterpret_cast<uint8_t *>(dst);
    __builtin_memcpy(b,detail::request.data,frameSize);
    __builtin_memset(b+frameSize,0,page-frameSize);
    return true;
}
inline bool matchesRequest(const uint32_t *p,unsigned txn,unsigned available=page){
    if(!p || (uintptr_t(p)&3) || txn!=transaction || available<page)return false;
    const auto *b=reinterpret_cast<const uint8_t *>(p);
    if(__builtin_memcmp(b,detail::request.data,frameSize))return false;
    for(unsigned i=frameSize;i<page;++i)if(b[i])return false;
    return true;
}
inline bool acceptedResponse(const uint32_t *p,unsigned bytes,unsigned txn){
    if(!p || (uintptr_t(p)&3) || bytes!=responseSize || txn!=transaction)return false;
    if(p[0]!=1 || p[1]!=1 || p[2]!=7 || p[3]!=1 || p[4]>1 ||
       p[5]!=14 || p[6]!=1 || p[7]!=0x4000)return false;
    const auto *q=reinterpret_cast<const uint8_t *>(p+8);
    // Only the common result/error pair and zero QRTR padding are accepted.
    return q[0]==2 && q[1]==transaction && !q[2] && q[3]==0x23 && !q[4] &&
           q[5]==7 && !q[6] && q[7]==2 && q[8]==4 && !q[9] &&
           !q[10] && !q[11] && !q[12] && !q[13] && !q[14] && !q[15];
}
// The caller must validate this response and its full RX page before
// continuing. A valid frame with confirm_rx=1 requires QRTR RESUME_TX.
inline bool needsResume(const uint32_t *p,unsigned bytes,unsigned txn){
    return acceptedResponse(p,bytes,txn) && p[4]==1;
}
} // namespace tb_wlfw::wlancfg

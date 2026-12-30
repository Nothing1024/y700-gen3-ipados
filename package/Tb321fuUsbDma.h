// SPDX-License-Identifier: BSD-2-Clause-Patent
// 4 KiB stage-1 mappings for the device controller. No identity mappings.
// A caller holds the per-controller lock across a complete reserve or release.
// Descriptors remain owned and wired by the caller until unmap.
#pragma once
#include <stdint.h>
namespace tb_usb {
constexpr uint64_t ramStart=0x8c007c000ull,ramEnd=ramStart+0x300000000ull;
constexpr uint64_t mask=0xffffff000ull;
constexpr uint64_t writePte=0x60000000000f43ull; // RW AF SH=inner nG PXN UXN
constexpr uint64_t readPte=writePte|0x80ull;
constexpr unsigned window=0x20000000, pages=16384, clients=1024, granule=4096;
constexpr unsigned tableBytes=(2+pages/512)*granule;
static_assert(!(window&0x1fffffu) && window+pages*granule<1u<<30,"one L2");
inline bool physical(uint64_t pa) {return pa>=ramStart && pa<ramEnd && !(pa&4095);}
struct Mapping {
    uintptr_t memory,command;
    uint32_t address,length,first,count;
};
struct Pool {
    uint64_t *leaf=nullptr;
    uint64_t tableBase=0;
    bool poisoned=false;
    unsigned active=0,used=0,peak=0,requests=0,removed=0,errors=0,reason=0;
    Mapping slots[clients]={};
    bool init(uint64_t *root,uint64_t base,uint64_t available) {
        if(leaf || !root || !physical(base) || base>ramEnd-tableBytes || available<tableBytes ||
           (reinterpret_cast<uintptr_t>(root)&7))return false;
        for(unsigned i=0;i<tableBytes/8;++i)root[i]=0;
        root[0]=(base+4096)|3;
        for(unsigned i=0;i<pages/512;++i)root[512+(window>>21)+i]=(base+(2+i)*4096)|3;
        tableBase=base;leaf=root+1024;
        return true;
    }
    uint64_t reject(unsigned value) {++errors;reason=value;return 0;}
    unsigned freeRun(unsigned count) const {
        // A permanent invalid page on either end and between live buffers.
        unsigned run=0;
        for(unsigned k=0;k<pages;++k) {
            if(leaf[k])run=0;
            else if(++run==count+2)return k-count;
        }
        return pages;
    }
    template<class Physical,class Flush>
    uint64_t reserve(uintptr_t memory,uintptr_t command,uint64_t off,uint64_t length,uint64_t capacity,
                     unsigned access,uint64_t alignment,unsigned bits,Physical &segment,Flush &sync) {
        ++requests;
        if(!memory || !leaf || poisoned || !length || length>(pages-2)*4096 ||
           off>capacity || length>capacity-off)return reject(1);
        // R/W access, ordinary wired data or a physically contiguous buffer.
        // Device memory, identity, fixed address and unknown requests fail.
        if(!(access&3) || access&~0x153u || bits<30 || bits>64 ||
           alignment>4096 || (alignment&(alignment-1)))return reject(2);
        unsigned slot=0;
        while(slot<clients && slots[slot].length)++slot;
        if(slot==clients)return reject(3);
        uint64_t n=0;
        const uint64_t firstPa=segment(off,&n);
        const unsigned delta=firstPa&4095;
        if(!firstPa || !n || (alignment && (delta&(alignment-1))))return reject(4);
        const unsigned count=(delta+length+4095)>>12;
        const unsigned first=freeRun(count);
        if(first==pages)return reject(5);
        uint64_t done=0;
        unsigned k=0;
        for(;k<count;++k) {
            uint64_t pa=segment(off+done,&n),base=pa&~4095ull;
            unsigned pos=k?0:delta;
            uint64_t chunk=4096-pos;
            if(chunk>length-done)chunk=length-done;
            if(!physical(base) || (base>=tableBase && base<tableBase+tableBytes) ||
               (pa&4095)!=pos || (!k && pa!=firstPa) || n<chunk)break;
            leaf[first+k]=base|((access&2)?writePte:readPte);
            done+=chunk;
        }
        if(k!=count || done!=length || !sync(leaf+first,count*8)) {
            // No IOVA is returned for a partial or unflushed mapping.
            for(unsigned i=0;i<k;++i)leaf[first+i]=0;
            if(k==count || (k && !sync(leaf+first,k*8)))poisoned=true;
            if(poisoned && k) (void)sync(leaf+first,k*8);
            return reject(poisoned?7:6);
        }
        const unsigned address=window+first*4096+delta;
        slots[slot]={memory,command,address,uint32_t(length),first,count};
        ++active;used+=count;if(used>peak)peak=used;
        return address;
    }
    template<class Flush> bool release(uintptr_t memory,uintptr_t command,uint64_t address,uint64_t length,Flush &sync) {
        if(!leaf || !length || !memory)return reject(8);
        for(auto &m:slots) {
            if(m.memory!=memory || m.command!=command || m.address!=address || m.length!=length)continue;
            for(unsigned i=0;i<m.count;++i)leaf[m.first+i]=0;
            if(!sync(leaf+m.first,m.count*8)) {
                poisoned=true;return reject(9);
            }
            used-=m.count;--active;++removed;m={};return true;
        }
        return reject(10);
    }
    uint64_t translate(uint64_t address) const {
        if(!leaf || poisoned || address<window || address>=window+pages*4096)return 0;
        const uint64_t pte=leaf[(address-window)>>12];
        return pte?(pte&mask)|(address&4095):0;
    }
};
}

// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>
#include "Tb321fuUsbDma.h"
namespace tb_usb {
constexpr uint32_t runBit=1u<<31,softReset=1u<<30;
constexpr unsigned coreIrq=32+133; // Interrupt 133 from usb@a600000. Not a GPIO.
constexpr uint64_t baseAddress=0x0a60c000ull;
constexpr uint32_t afterReset(uint32_t cfg) {
    // HS, address zero. SET_ADDRESS is owned by the device stack from here.
    return cfg&~(7u|(127u<<3));
}
inline bool dataRegister(unsigned off) {
    // DWC3 globals, one event ring, device registers and endpoint commands.
    // Do not let a device driver reach OTG, host or PHY control ranges.
    return !(off&3) && ((off>=0x100 && off<=0x1fc) || off==0x200 || off==0x2c0 ||
             (off>=0x300 && off<=0x3fc) || (off>=0x400 && off<=0x40c) ||
             (off>=0x700 && off<=0x73c) || (off>=0x800 && off<=0x9fc));
}
inline bool writable(unsigned off) {
    return dataRegister(off) && (off==0x100 || off==0x104 || off==0x108 || off==0x10c ||
        off==0x110 || off==0x114 || off==0x118 || off==0x11c || off==0x12c || off==0x130 ||
        (off>=0x300 && off<0x410) || off==0x700 || off==0x704 || off==0x708 ||
        off==0x710 || off==0x714 || off==0x720 || off>=0x800);
}
inline bool windowRange(uint64_t addr,uint64_t size) {
    return addr>=window+4096 && addr<window+(pages-1)*4096 && size &&
           size<=window+(pages-1)*4096-addr;
}
inline unsigned numPackets(uint32_t hw0,uint32_t hw6,uint32_t hw7) {
    unsigned width=((hw0>>8)&255)|(((hw6>>8)&3)<<8);
    unsigned bytes=(hw7>>16)*width/8u;
    unsigned n=bytes>40?(bytes-40)/1024:0;
    return n>16?16:n?n:1;
}
inline bool safeWrite(unsigned off,uint32_t &value,bool armed,bool ringOk) {
    if(!writable(off))return false;
    if(off==0x110) {
        if(value&(1u<<11))return false;
        value=(value&~0x3000u)|0x2000u;
    }
    if(off==0x400 && value && !windowRange(value,1))return false;
    if(off==0x404 && value)return false;
    if(off==0x700)value&=~7u; // retain inherited high-speed-only operation
    if(off==0x704 && (value&runBit) && (!armed || !ringOk || (value&softReset)))return false;
    return true;
}
}

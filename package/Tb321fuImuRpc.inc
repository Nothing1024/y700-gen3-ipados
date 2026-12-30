// SPDX-License-Identifier: BSD-2-Clause-Patent
// Invoked once on the serialized ADSP worker in the timed sensor profile.
// This profile cannot run the display/USB probes or claim their banks.
struct ImuPage {
    Window w;
    uint32_t get(unsigned at) const {return rd(w,at);}
    void set(unsigned at,uint32_t val) {wr(w,at,val);}
    bool sync() {
        set(0x618,0);set(0x7f0,0);
        for(unsigned n=0;n<100000;++n)if(!(get(0x7f4)&1))return true;
        return false;
    }
};
static ImuPage imuGlobal,imuBank;
static tb_imu::State imuState;
static int imuSetup;
static unsigned rpcUp,rpcDown,rpcReplies,rpcErrors,lastResult;
static __attribute__((noinline)) int prepareSensorRpc() {
    if(!tb321fu_imu_available() || !sensorRpcChannel || sensorMemory ||
        !mapWindow(imuGlobal.w,0x15000000,0x2000) || !tb_imu::inventory(imuGlobal) ||
        !mapWindow(imuBank.w,0x150c5000,4096))return -1;
    static_assert(tb_imu::bytes==(3+rpcPages)*4096 && tb_imu::address==sensorIova,
                  "Unexpected sensor memory geometry");
    sensorMemory=IOBufferMemoryDescriptor::inTaskWithOptions(kernel_task,
        (IOOptionBits)kIODirectionInOut | (IOOptionBits)kIOMemoryPhysicallyContiguous |
        (IOOptionBits)kIOMemoryMapperNone,tb_imu::bytes,4096);
    if(!sensorMemory || sensorMemory->prepare()!=kIOReturnSuccess)return -2;
    IOByteCount available=0;
    uint64_t pa=sensorMemory->getPhysicalSegment(0,&available,kIOMemoryMapperNone);
    auto *p=static_cast<uint8_t *>(sensorMemory->getBytesNoCopy());
    if(!p || !tb_imu::build(reinterpret_cast<uint64_t *>(p),pa,available))return -3;
    // Pin until reset, even if MMU readback fails. Do not recycle a live page.
    sensorRpcPage=p+12288;
    for(unsigned off=0;off<tb_imu::bytes;off+=64)
        __asm__ volatile("dc civac, %0"::"r"(p+off):"memory");
    __asm__ volatile("dsb sy":::"memory");
    return imuState.enable(imuGlobal,imuBank,pa);
}

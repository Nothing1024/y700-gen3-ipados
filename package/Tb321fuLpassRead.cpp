// SPDX-License-Identifier: BSD-2-Clause-Patent
// The LPASS survey only reads the handed-off coordination structures.
// Only the LPASS build can start the signed DSP image after checking
// the survey, the GPU and the dedicated startup argument.
#include <IOKit/IOService.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOLib.h>
#include <libkern/c++/OSSharedPtr.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include "Tb321fuProfile.h"
#include "QcomSmem.h"
#include "QcomSmp2p.h"
#include "QcomRpmh.h"
#include "Tb321fuDisplayDomains.h"

#if defined(TB321FU_MOTION_ORDER)
#if !defined(TB321FU_LPASS) || defined(TB321FU_DESKTOP_USB) || (TB321FU_MOTION_ORDER!=15 && TB321FU_MOTION_ORDER!=25)
#error "Expected an isolated timed motion build with one launch window"
#endif
static void startTimedLpass(unsigned seconds,unsigned when);
#endif
namespace {
struct Region {
    OSSharedPtr<IOMemoryMap> map;
    volatile uint8_t *data=nullptr;
    bool open(uint64_t addr,unsigned size) {
        if(!((addr==0x15000000 && size==0x2000) || (addr==0x150c5000 && size==0x1000) ||
             (addr==0x81d00000 && size==0x200000) || (addr==0xc300000 && size==4096) ||
             (addr==0x81c60000 && size==0x20000) || (addr==0x17a20000 && size==0x10000)))return false;
        IODeviceMemory *mem=IODeviceMemory::withRange(addr,size);
        if(!mem)return false;
        map=OSSharedPtr<IOMemoryMap>(mem->map(kIOMapReadOnly|kIOMapAnywhere|kIOMapInhibitCache),OSNoRetain);
        mem->release();
        if(!map || map->getPhysicalAddress()!=addr || map->getLength()!=size)return false;
        data=reinterpret_cast<volatile uint8_t *>(map->getVirtualAddress());
        return data!=nullptr;
    }
    uint32_t get(unsigned at) const {return *reinterpret_cast<const volatile uint32_t *>(data+at);}
};
struct Survey {
    int stage=0,remote=-1,hosts=-1,common=-1;
    unsigned part=0,bytes=0,items=0,qmp=0,rsc=0,irq=0,active[2]={},mask[2]={};
    uint32_t rails[4]={},levels[4]={},arc[4]={};
    uint32_t mailbox=0,words=0;
};
Survey data;
struct SensorDmaSurvey {
    int result=0;
    uint32_t cr=0,conflicts=0,users=0,active=0,attr=0,attr2=0,ctrl=0,fsr=0,tcr=0;
    uint32_t sm[2]={},route[2]={},signature=0,touch=0,touchRoute=0,globalFsr=0;
    int inspect() {
        Region global,bank;
        if(!global.open(0x15000000,0x2000))return -1;
        cr=global.get(0);
        if(!tb321fu_apps_cr0(cr) || global.get(0x20)!=0x4c017e6b ||
            global.get(0x24)!=0x60000047 || global.get(0x28)!=0x5111)return -2;
        globalFsr=global.get(0x48);
        for(unsigned i=0;i<107;++i) {
            uint32_t val=global.get(0x800+i*4),dest=global.get(0xc00+i*4);
            if(i==6){touch=val;touchRoute=dest;}
            if(i<6){signature=(signature*31+val)*31+dest;}
            if(i==105 || i==106) {sm[i-105]=val;route[i-105]=dest;}
            if(!(val>>31))continue;
            ++active;
            if((dest&0xff)==69)++users;
            unsigned mask=(val>>16)&0x7fff;
            if(!((val^0x1004)&0x7fff&~(mask|0x80)) ||
               !((val^0x1044)&0x7fff&~(mask|0x20)))++conflicts;
        }
        if(conflicts || users || globalFsr || active!=7 || touch!=0x800000a3 || touchRoute!=70 || (sm[0]>>31) || (sm[1]>>31))return -3;
        attr=global.get(0x1000+4*69);attr2=global.get(0x1800+4*69);
        if(!bank.open(0x150c5000,0x1000))return -4;
        ctrl=bank.get(0);fsr=bank.get(0x58);tcr=bank.get(0x10);
        return (ctrl&1) || attr || attr2 || fsr?-5:1;
    }
} survey;

int observe(Survey &s) {
    Region shared,aoss,rsc,db;
    if(!shared.open(0x81d00000,0x200000))return -1;
    QcomSmem sm={shared.data,0x200000};
    QcomSmemPartition pair={},common={};
    s.hosts=qcom_smem_partition(&sm,QCOM_SMEM_HOST_APPS,2,&pair);
    s.common=qcom_smem_partition(&sm,QCOM_SMEM_HOST_GLOBAL,QCOM_SMEM_HOST_GLOBAL,&common);
    if(!s.hosts) {
        s.part=pair.offset;s.bytes=pair.size;
        const uint16_t ids[]={443,429,478,479,480};
        for(unsigned i=0;i<5;++i) {
            uint32_t at=0,bytes=0;
            if(qcom_smem_find(&sm,&pair,ids[i],&at,&bytes))continue;
            if((at&3) || bytes>sm.size || at>sm.size-bytes)return -2;
            s.items|=1u<<i;
            if(i==0 && bytes>=QCOM_SMP2P_ITEM_BYTES) {
                QcomSmp2p peer={};
                peer.in=reinterpret_cast<volatile uint32_t *>(sm.base+at);
                peer.remote_pid=2;
                const int index=qcom_smp2p_check_in(peer.in,0,2)?-1:qcom_smp2p_find_in(&peer,"slave-kernel");
                if(index>=0)s.remote=static_cast<int>(qcom_smp2p_in_value(&peer,index));
            }
        }
    }
    if(!aoss.open(0xc300000,4096))return -3;
    if(aoss.get(0)==0x4d41494c) {
        s.qmp=1;
        for(unsigned i=0;i<4;++i)if(aoss.get(0xc+i*8+(i>=2?8:0))==0xffff)s.qmp|=2u<<i;
        s.words=aoss.get(0x34);s.mailbox=aoss.get(0x38);
    }
    if(!rsc.open(0x17a20000,0x10000))return -4;
    s.rsc=rsc.get(0);
    if(!s.rsc || s.rsc==~0u)return -5;
    auto l=qcom_rsc_layout(s.rsc);
    s.irq=rsc.get(0xd00);
    for(unsigned i=0;i<2;++i){
        unsigned off=0xd00+i*l.tcs_stride;
        s.active[i]=rsc.get(off+l.status);s.mask[i]=rsc.get(off+l.cmd_enable);
    }
    if(!db.open(0x81c60000,0x20000))return -6;
    auto *copy=static_cast<uint32_t *>(IOMallocData(0x20000));
    if(!copy)return -7;
    for(unsigned i=0;i<0x20000;i+=4)copy[i/4]=db.get(i);
    const char *names[]={"cx.lvl","mx.lvl","lcx.lvl","lmx.lvl"};
    for(unsigned i=0;i<4;++i) {
        QcomRpmhResource r={};
        if(!qcom_cmd_db_find(reinterpret_cast<uint8_t *>(copy),0x20000,names[i],&r)) {
            s.rails[i]=r.address;s.levels[i]=r.level_count;
            if(qcom_rpmh_level_index(&r,384,&s.arc[i]))s.arc[i]=~0u;
        }
    }
    IOFreeData(copy,0x20000);
    return 1;
}
void worker(void *,wait_result_t) {
    int stage=observe(data);
    unsigned imu=tb321fu_setting("tb-imu",3);
    if(stage==1 && imu)
    {
        survey.result=survey.inspect();
        printf("[TB321FU-IMU-INIT] gate=%d active=%u conflict=%u users=%u ctl=%x fsr=%x\n",
               survey.result,survey.active,survey.conflicts,survey.users,survey.ctrl,survey.fsr);
    }
    __atomic_store_n(&data.stage,stage,__ATOMIC_RELEASE);
#if defined(TB321FU_MOTION_ORDER) && TB321FU_MOTION_ORDER==15
    // This thread is launched only after the 15 s CPU check. Do not wait
    // for the survey on the watchdog thread or retry at the 25 s tick.
    unsigned seconds=0;
    if(PE_parse_boot_argn("tb321fu-capture-sec",&seconds,sizeof seconds))
        startTimedLpass(seconds,15);
#endif
    (void)thread_terminate(current_thread());
}
} // namespace
extern "C" void tb321fu_lpass_sample(unsigned seconds) {
    unsigned mode=tb321fu_setting("tb-dsp",2);
    if((mode!=1 && mode!=2) || (seconds<40 && !tb321fu_desktop()))return;
    thread_t job=nullptr;
    if(kernel_thread_start(worker,nullptr,&job)==KERN_SUCCESS)thread_deallocate(job);
    else __atomic_store_n(&data.stage,-99,__ATOMIC_RELEASE);
}
#if defined(TB321FU_LPASS)
extern "C" {
extern volatile uint32_t tb321fu_gpu_stage;
extern volatile int32_t native_adsp_stats[16],native_qrtr_stats[16];
extern uint32_t tb321fu_proxy_status[10];
extern uint32_t native_ssc_diag[8],native_ssc_packets;
extern volatile uint32_t native_ssc_counts[4];
int nt01_sensor_snapshot(unsigned,unsigned *,uint32_t [3],uint64_t *);
extern char native_adsp_text[96],native_qrtr_text[96];
void tb321fu_lpass_probe(void);
void tb321fu_battery_report(void);
void tb321fu_audio_report(void);
void tb321fu_audio_open(void);
void tb321fu_imu_report(void);
void tb321fu_motion_start(void);
void tb321fu_motion_report(void);
}
static int gate;
extern "C" bool tb321fu_imu_available(void) {
    unsigned mode=tb321fu_setting("tb-imu",3),duration=0,other=0;
    PE_parse_boot_argn("tb321fu-capture-sec",&duration,sizeof duration);
    return __atomic_load_n(&gate,__ATOMIC_ACQUIRE)==1 &&
        __atomic_load_n(&data.stage,__ATOMIC_ACQUIRE)==1 &&
        survey.result==1 && survey.active==7 && !survey.conflicts && !survey.users &&
        (mode==2 || mode==3) && tb321fu_dsp_duration(duration) &&
        !PE_parse_boot_argn("tb-dpu",&other,sizeof other) && !PE_parse_boot_argn("tb-usb",&other,sizeof other) &&
        !PE_parse_boot_argn("tb-bat",&other,sizeof other);
}
extern "C" bool tb321fu_lpass_vote_allowed(unsigned a,unsigned x,unsigned b,unsigned y) {
    if (__atomic_load_n(&gate,__ATOMIC_ACQUIRE)!=1 || a!=0x30030 || b!=0x30040) return false;
    return (x==7 && y==4) || (!x && !y);
}
#endif

#if defined(TB321FU_MOTION_ORDER)
extern "C" void tb321fu_lpass_start(unsigned seconds) {
    startTimedLpass(seconds,25);
}
static void startTimedLpass(unsigned seconds,unsigned when) {
    static unsigned claimed;
    unsigned idle=0;
    if(when!=TB321FU_MOTION_ORDER ||
       !__atomic_compare_exchange_n(&claimed,&idle,when,false,__ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE))return;
    unsigned duration=0,id=0,pet=0,reset=0,smp=0;
    if(!tb321fu_desktop() ||
       seconds!=180 || !tb321fu_desktop_scanout() ||
       !PE_parse_boot_argn("tb321fu-capture-sec",&duration,sizeof duration) || duration!=seconds ||
       !PE_parse_boot_argn("tb321fu-sample",&id,sizeof id) || !id || id>9999999 ||
       !PE_parse_boot_argn("tb321fu-wdt-pet",&pet,sizeof pet) || pet!=1 ||
       !PE_parse_boot_argn("ramoops_reset",&reset,sizeof reset) || reset!=1 ||
       !PE_parse_boot_argn("smp",&smp,sizeof smp) || smp!=1)return;
#else
extern "C" void tb321fu_lpass_start(unsigned seconds) {
#endif
#if defined(TB321FU_LPASS)
    if (!tb321fu_dsp_duration(seconds) || tb321fu_setting("tb-dsp",2)!=2) return;
    const auto &s=data;
    int result=1;
    if (__atomic_load_n(&data.stage,__ATOMIC_ACQUIRE)!=1) result=-1;
    else if (s.remote!=-1 || s.items!=0xc || s.hosts || s.common || s.part!=0x19f000 || s.bytes!=0x60000) result=-2;
    else if (s.qmp!=0xf || s.mailbox!=0x128 || s.words!=0x2d8) result=-3;
    else if (s.rsc!=0x30200 || s.irq!=1 || s.active[0]!=1 || s.mask[0] ||
             s.rails[0]!=0x30000 || s.rails[1]!=0x30010 ||
             s.rails[2]!=0x30030 || s.levels[2]!=8 || s.arc[2]!=7 ||
             s.rails[3]!=0x30040 || s.levels[3]!=5 || s.arc[3]!=4) result=-4;
    else if (__atomic_load_n(&tb321fu_gpu_stage,__ATOMIC_ACQUIRE)!=3) result=-5;
#if defined(TB321FU_MOTION_ORDER)
    else if (survey.result!=1 || survey.active!=7 || survey.conflicts || survey.users) result=-6;
#endif
    __atomic_store_n(&gate,result,__ATOMIC_RELEASE);
    if (result==1) {tb321fu_lpass_probe();tb321fu_motion_start();tb321fu_audio_open();}
#else
    (void)seconds;
#endif
}

extern "C" void tb321fu_lpass_report(uint32_t *b) {
    int stage=__atomic_load_n(&data.stage,__ATOMIC_ACQUIRE);
#if defined(TB321FU_LPASS)
    int allowed=__atomic_load_n(&gate,__ATOMIC_ACQUIRE);
    if (allowed) {
        const volatile int32_t *a=native_adsp_stats,*q=native_qrtr_stats;
        if (b) {
            b[9]=allowed;b[10]=a[0];b[11]=a[1];b[12]=a[3];b[13]=a[11];
            b[14]=a[13];b[15]=a[14];b[16]=q[0];b[17]=q[9];b[18]=a[15];
        } else {
            tb321fu_battery_report();
            tb321fu_audio_report();
            unsigned imu=tb321fu_setting("tb-imu",3);
            if (imu==1 || imu==2 || imu==3) {
                if (imu==3) tb321fu_motion_report();
                if (imu>=2) tb321fu_imu_report();
                const auto &v=survey;
                printf("[TB321FU-IMU-DMA] gate=%d cr=%x active=%u conflict=%u users=%u 105=%x/%x 106=%x/%x bank69=%x/%x/%x/%x/%x touch=%x/%x initial=%x global=%x\n",
                    v.result,v.cr,v.active,v.conflicts,v.users,v.sm[0],v.route[0],v.sm[1],v.route[1],
                    v.attr,v.attr2,v.ctrl,v.fsr,v.tcr,v.touch,v.touchRoute,v.signature,v.globalFsr);
                const uint32_t *d=native_ssc_diag;
                printf("[TB321FU-IMU] packets=%u lookup=%u sub=%u ack=%u status=%x types=%x found=%x reason=%x event=%u\n",
                    native_ssc_packets,d[0],d[1],d[2],d[3],d[4],d[5],d[6],d[7]);
                for (unsigned n=1;n<=2;++n) {
                    uint32_t v[3]={};unsigned sequence=0;uint64_t ts=0;
                    int valid=nt01_sensor_snapshot(n,&sequence,v,&ts);
                    printf("[TB321FU-IMU-DATA] stream=%u valid=%d count=%u time=%llu xyz=%x/%x/%x\n",
                        n,valid,__atomic_load_n(&native_ssc_counts[n],__ATOMIC_ACQUIRE),
                        static_cast<unsigned long long>(ts),v[0],v[1],v[2]);
                }
            }
            auto *r=tb321fu_proxy_status;
            printf("[TB321FU-ADSP-POWER] start=%u/%u/%x/%x/%x release=%u/%u/%x/%x/%x\n",
                   r[0],r[1],r[2],r[3],r[4],r[5],r[6],r[7],r[8],r[9]);
            printf("[TB321FU-ADSP] gate=%d stage=%d status=%d ipcc=%d remote=%d items=%x qmp=%x power=%d kb=%d ms=%d rx=%d tx=%d links=%x unknown=%d scm=%d/%d votes=%x text=%.95s\n",
                   allowed,a[0],a[1],a[2],a[3],a[4],a[5],a[6],a[7],a[8],a[9],a[10],a[11],a[12],a[13],a[14],a[15],native_adsp_text);
            printf("[TB321FU-QRTR] stage=%d rx=%d data=%d bad=%d tx=%d refused=%d requests=%d answers=%d node=%d services=%d up=%d down=%d names=%.95s\n",
                   q[0],q[1],q[2],q[3],q[4],q[5],q[6],q[7],q[8],q[9],q[10],q[11],native_qrtr_text);
        }
    }
#endif
    if(!stage)return;
    const auto &s=data;
    if(b) {
        b[0]=static_cast<uint32_t>(stage);b[1]=static_cast<uint32_t>(s.hosts);
        b[2]=s.items;b[3]=static_cast<uint32_t>(s.remote);b[4]=s.qmp;
        b[5]=s.rsc;b[6]=s.irq;b[7]=s.rails[0];b[8]=s.rails[1];return;
    }
    printf("[TB321FU-LPASS] stage=%d hosts=%d global=%d offset=%x size=%x items=%x remote=%d qmp=%x mailbox=%x/%x rsc=%x irq=%x active=%x/%x masks=%x/%x\n",
        stage,s.hosts,s.common,s.part,s.bytes,s.items,s.remote,s.qmp,s.mailbox,s.words,s.rsc,s.irq,
        s.active[0],s.active[1],s.mask[0],s.mask[1]);
    printf("[TB321FU-LPASS-ARC] cx=%x/%u/%u mx=%x/%u/%u lcx=%x/%u/%u lmx=%x/%u/%u\n",
        s.rails[0],s.levels[0],s.arc[0],s.rails[1],s.levels[1],s.arc[1],
        s.rails[2],s.levels[2],s.arc[2],s.rails[3],s.levels[3],s.arc[3]);
}

// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Tb321fuDataReady.h"
#include <IOKit/IOBSD.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSIterator.h>
#include <libkern/c++/OSNumber.h>
#include <libkern/c++/OSString.h>
#include <sys/param.h>
#include <sys/vnode.h>
#include <sys/errno.h>
extern "C" {
extern volatile int native_owner_data_stage, native_owner_data_status, native_owner_data_readonly;
extern volatile uint32_t native_data_persist_state, native_data_persist_header, native_data_persist_gpt;
extern volatile uint64_t native_data_persist_first_lba, native_data_persist_errors, native_data_persist_pages;
int tb321fu_wait_data_volume(const char *);
unsigned tb321fu_data_wait_status(void);
}
namespace {
tb_data::Wait bootVolume{};
constexpr char expectedVolume[]="5D1A58A6-0172-489C-A08C-212C7CDC7162";
static tb_data::State dataNode(IOService *media){
    using tb_data::State;
    auto *id=OSDynamicCast(OSString,media->getProperty("UUID"));
    if(!id || !id->isEqualTo(expectedVolume))return State::Identity;
    IOService *parent=media;
    for(unsigned depth=0;parent && depth<64 && !parent->metaCast("NativeRamBlock");++depth)parent=parent->getProvider();
    if(!parent || !parent->metaCast("NativeRamBlock"))return State::Provider;
    auto *name=OSDynamicCast(OSString,media->getProperty(kIOBSDNameKey));
    auto *majorNumber=OSDynamicCast(OSNumber,media->getProperty(kIOBSDMajorKey));
    auto *minorNumber=OSDynamicCast(OSNumber,media->getProperty(kIOBSDMinorKey));
    if(!name || !majorNumber || !minorNumber)return State::NoName;
    if(!tb_data::diskName(name->getCStringNoCopy(),name->getLength()) ||
       majorNumber->unsigned64BitValue()>255 || minorNumber->unsigned64BitValue()>0xffffff)
        return State::Identity;
    const dev_t device=static_cast<dev_t>(makedev(majorNumber->unsigned32BitValue(),minorNumber->unsigned32BitValue()));
    if(device==NODEV)return State::Identity;
    char path[64]={};
    snprintf(path,sizeof path,"/dev/%s",name->getCStringNoCopy());
    vnode_t node=nullptr;
    int err=vnode_lookup(path,0,&node,vfs_context_current());
    if(err==ENOENT)return State::NoNode;
    if(err || !node)return State::Unavailable;
    bool ok=vnode_vtype(node)==VBLK && vnode_specrdev(node)==device;
    vnode_put(node);
    return ok?State::Ready:State::Device;
}
static tb_data::State dataPresence(){
    using tb_data::State;
    auto *match=IOService::serviceMatching("IOMedia");
    auto *attrs=OSDictionary::withCapacity(1);
    auto *wanted=OSString::withCString(expectedVolume);
    bool ok=match && attrs && wanted && attrs->setObject("UUID",wanted) &&
            match->setObject("IOPropertyMatch",attrs);
    OSSafeReleaseNULL(wanted);OSSafeReleaseNULL(attrs);
    OSIterator *it=ok?IOService::getMatchingServices(match):nullptr;
    OSSafeReleaseNULL(match);
    // IOService::copyExistingServices returns null for an empty matching
    // set as well as for allocation failure. A complete query can wait,
    // but it can never stand in for a uniquely identified device.
    if(!ok)return State::Unavailable;
    if(!it)return State::NoMedia;
    State state=State::NoMedia;
    OSObject *first=it->getNextObject();
    if(first){
        auto *media=OSDynamicCast(IOService,first);
        if(!media)state=State::Identity;
        else if(it->getNextObject())state=State::Duplicate;
        else state=dataNode(media);
    }
    it->release();
    return state;
}
static void reportData(){
    printf("[TB321FU-DATA] stage=%d rc=%d ro=%d attempts=%u deferred=%x last=%u persist=%u header=%u gpt=%x first=%llu pages=%llu errors=%llu\n",
           native_owner_data_stage,native_owner_data_status,native_owner_data_readonly,bootVolume.attempts,
           bootVolume.deferred,unsigned(bootVolume.last),native_data_persist_state,native_data_persist_header,
           native_data_persist_gpt,(unsigned long long)native_data_persist_first_lba,
           (unsigned long long)native_data_persist_pages,(unsigned long long)native_data_persist_errors);
}
}
extern "C" int tb321fu_wait_data_volume(const char *uuid){
    using tb_data::State;
    if(!uuid || strcmp(uuid,expectedVolume))return int(State::WrongVolume);
    auto probe=[](){return dataPresence();};
    auto rest=[](unsigned ms){IOSleep(ms);};
    auto state=bootVolume.run(probe,rest);
    printf("[TB321FU-DATA-LOOKUP] result=%u attempts=%u deferred=%x last=%u\n",unsigned(state),
            bootVolume.attempts,bootVolume.deferred,unsigned(bootVolume.last));
    return state==State::Ready?0:int(state);
}
// Preserve discovery state on the panic path even when printf is muted.
extern "C" unsigned tb321fu_data_wait_status(void){
    return (bootVolume.attempts<<16)|(bootVolume.deferred<<8)|unsigned(bootVolume.last);
}

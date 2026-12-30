// SPDX-License-Identifier: BSD-2-Clause-Patent
// Inside NativeLegacyDisplay. The work loop owns all transitions. The generic
// backend retains its BGRA path. In FP16 mode the only alternate target is GOP.
struct TbIo {
    volatile uint32_t *p;
    uint32_t get(unsigned off) const {return p[off/4];}
    void set(unsigned off,uint32_t x) {p[off/4]=x;}
    void barrier() {__asm__ volatile("dsb sy" ::: "memory");}
};
static inline bool tbDmaOk() {
    return (native_ufs_dpu_live(0)&1) && !(native_ufs_dpu_live(1)&0xc00001feu);
}
// Only the primary work loop can submit or complete a re-presentation.
// Never retain a cancelled request pointer. Tie the baseline to take()'s
// generation and keep it until confirmation or a verified return to GOP.
struct TbRepeat {
    uint64_t seq, baselineNs;
    uint32_t frame[2];
    bool issued, valid;
};
TbRepeat tbRepeat={};
__attribute__((noinline)) bool tbDpuPowered() {
    return primary && directOn && !backendActive && logicalPM &&
        mdp && mdpMap && mdpMap->getPhysicalAddress()==0x0ae01000u &&
        mdpMap->getLength()>=0x36270 && mdpMap->getVirtualAddress()==reinterpret_cast<uintptr_t>(mdp) &&
        tb321fu_dpu_power_holds_mmcx() && !tb321fu_display_is_asleep();
}
__attribute__((noinline)) bool tbScanPowered() {
    return tbDpuPowered() && !gPanelBlanked &&
        !__atomic_load_n(&native_legacy_panel_off,__ATOMIC_ACQUIRE);
}
bool tbRepeatAwake() {
    return tb_video::repeatEnabled() && !directBoot && tbDpuPowered();
}
// The first counter is the existing power-gated INTF1 observation. It checks
// DPU readiness, the MMCX vote and the existing mapping before reading. Both
// INTFs must still be active, as in Tb321fuDisplayRead.cpp. The mdp mapping
// starts 0x1000 past MDSS. No remapping, clock requests or polling loops.
__attribute__((noinline)) bool tbReadRepeatFrames(TbIo &io,uint32_t frame[2]) {
    if(!tbRepeatAwake() || !tb321fu_ipados27_frame_counter(&frame[0]))return false;
    const uint32_t left=io.get(0x3526c),right=io.get(0x3626c);
    if(left==~0u || right==~0u || !(left&right&1u))return false;
    frame[1]=io.get(0x360ac);
    return true;
}
__attribute__((noinline)) bool tbCanRepeat(const OriginalLegacySwapRequest *request,
        OSObject *surface,IOMemoryDescriptor *memory,int id,uint32_t from) {
    const auto &s=directSlots[id];
    return tb_video::repeatEnabled() && !tb_video::blocked && !directBoot && !tbRepeat.issued &&
        traceGpuComplete && !transferred && id==shownSlot &&
        !gpuBypass && !gpuRequest && !latchRequest && !stagedRequest &&
        pendingSlot<0 && stagedSlot<0 && shownStride==tb_fp16::rgba16f.stride &&
        request && request==pendingSwapRequest() && isValidated(request) && !seqOf(request) &&
        surface && memory && s.surface==surface && s.memory==memory && s.iova==from &&
        scanReturn.lastShown()==memory && !scanReturn.back(memory) &&
        !snapshotPin.active() && !snapshotPin.hasDeferredRetire() && !snapshotPin.isPinnedSlot(id) &&
        (!&native_dpu_ubwc_companion_matches ||
         native_dpu_ubwc_companion_matches(s.anchorPhysical,s.compMemory,s.ubwc.active));
}
__attribute__((noinline)) bool tbRepeatAdvanced(TbIo &io,uint64_t ns) {
    if(!tbRepeat.seq || !latchRequest || latchRequest!=pendingSwapRequest() ||
       seqOf(latchRequest)!=tbRepeat.seq || pendingSlot!=shownSlot ||
       snapshotPin.active() || snapshotPin.hasDeferredRetire() || snapshotPin.isPinnedSlot(pendingSlot))return false;
    const auto &s=directSlots[pendingSlot];
    if(!s.memory || scanReturn.lastShown()!=s.memory || scanReturn.back(s.memory) ||
       scanReturn.peekRetired(tbRepeat.seq) || s.iova!=tb_scan::window+unsigned(pendingSlot)*tb_scan::slotSize)
        return false;
    uint32_t frame[2];
    if(!tbReadRepeatFrames(io,frame))return false;
    if(ns<tbRepeat.baselineNs)return false;
    const uint64_t limit=(ns-tbRepeat.baselineNs)/4000000ull+2;
    if(!tbRepeat.valid || limit>=0x8000u) {
        // The post-flush read was unavailable, or wrap is now ambiguous.
        // Recover only this pending generation. Never grant completion on
        // the new baseline, and leave the fault and submit block in place.
        if(!tb_video::blocked || !tb_fp16::matches(io,s.iova,true,tb_video::bootCsc,tb_video::fp16Gc()) ||
           !tbDmaOk())return false;
        tbRepeat.frame[0]=frame[0];tbRepeat.frame[1]=frame[1];
        tbRepeat.baselineNs=ns;
        tbRepeat.valid=true;
        return false;
    }
    // Same low 16 bits as panel_rate(). Handles both 16- and 32-bit wrap.
    // Keep the observation under half the counter range, allow two edges
    // of sampling skew above the maximum 240 Hz and reject diverging links.
    const uint32_t a=(frame[0]-tbRepeat.frame[0])&0xffffu;
    const uint32_t b=(frame[1]-tbRepeat.frame[1])&0xffffu;
#ifdef TB321FU_REPEAT25_FRAMES
    TB321FU_REPEAT25_FRAMES(a,b);
#endif
    return a && b && a<=limit && b<=limit &&
           (a>b?a-b:b-a)<=1;
}
// Only accept a stable, symmetric CSC10 control word consisting solely of
// documented enable and input-format bits. Never touch coefficient registers.
__attribute__((noinline)) bool tbCaptureBoot(TbIo &io) {
    using namespace tb_fp16;
    if(tb_video::captured)return true;
    const uint32_t a=io.get(kVig0+kCsc10), b=io.get(kVig0+kVigStep+kCsc10);
    const uint32_t status=tb_video::inspect(mdp);
    uint32_t detail=(a&3u)|((b&3u)<<2)|(a>3?16u:0u)|(b>3?32u:0u);
    detail|=(~(status&(status>>8))&63u)<<6;
    detail|=(~(status>>16)&15u)<<12;
    __atomic_fetch_or(&tb_video::pipeCheck,detail,__ATOMIC_RELAXED);
    if(a!=b || a>3 || status!=0xf3f3fu || !matches(io,kBootIova,false,a) ||
       a!=io.get(kVig0+kCsc10) || b!=io.get(kVig0+kVigStep+kCsc10))return false;
    tb_video::bootCsc=a;
    tb_video::captured=true;
    return true;
}
// Used only by the existing handoff snapshot. The old scanout is pinned
// during conversion. Never reinterpret two half channels as one BGRA pixel.
static __attribute__((noinline)) void tbHalfSnapshot(IOMemoryDescriptor *memory,
        uint32_t width,uint32_t height,uint32_t stride,uint8_t *dst,uint64_t length,uint32_t pitch) {
    if(!tb_fp16::layout(width,height,stride,memory->getLength()) || !dst || pitch!=kBootStride)return;
    IOMemoryMap *source=memory->map(kIOMapAnywhere|kIOMapReadOnly|kIOMapCopybackCache);
    if(source && source->getVirtualAddress() && source->getLength()==memory->getLength()) {
        flush_dcache64((addr64_t)source->getVirtualAddress(),(unsigned)source->getLength(),false);
        if(convertHalfRows(dst,length,pitch,reinterpret_cast<const void *>(source->getVirtualAddress()),
                           source->getLength(),stride,width,height)) {
            __asm__ volatile("dsb sy" ::: "memory");
            tb_video::flag(1u<<24);
        }
    }
    OSSafeReleaseNULL(source);
}
// A repeat can be refused before a flush is issued. Protect the ordinary
// fallback too, including each read following a scheduler sleep.
__attribute__((noinline)) bool tbRestoreReady(TbIo &io) {
    for(unsigned n=0;;++n) {
        if(tb_video::repeatEnabled() && (!tbRepeatAwake() || !tbDmaOk()))return false;
        if(!io.get(kCtlFlush))return true;
        if(n==24)return false;
        IOSleep(1);
    }
}
__attribute__((noinline)) bool tbRestore() {
    if(directBoot)return true;
    if(!mdp || !directOn || backendActive)return false;
    TbIo io{mdp};
    // Cancellation must be able to recover even with a failed frame counter.
    const int id=pendingSlot>=0?pendingSlot:shownSlot;
    if(id<0 || id>=int(kDirectSlots))return false;
    // The old scanout remains pinned until BOTH pipes are reading the GOP.
    if(!tbRestoreReady(io))return false;
    if(!tb_fp16::matches(io,kBootIova,false,tb_video::bootCsc,tb_video::fp16Gc()) &&
       !tb_fp16::submit(io,directSlots[id].iova,true,kBootIova,false,tb_video::bootCsc,tb_video::fp16Gc()))return false;
    if(!tbRestoreReady(io))return false;
    if(!tb_fp16::matches(io,kBootIova,false,tb_video::bootCsc,tb_video::fp16Gc()) || !tbDmaOk())return false;
    tb_video::flag(1u<<23);
    tbRepeat={};
    directBoot=true;shownSlot=-1;pendingSlot=-1;shownStride=kBootStride;
    native_legacy_direct[8]=native_legacy_direct[8]+1;
    return true;
}
__attribute__((noinline)) bool tbPresentHalf(const OriginalLegacySwapRequest *request,
        OSObject *surface,IOMemoryDescriptor *memory,uint64_t width,uint64_t height,
        uint64_t stride,uint64_t allocation) {
    using namespace tb_video;
    if(blocked)return refused();
    if(!directOn || backendActive || !mdp || !latchTimer || !fenceTimer || !traceGpuComplete ||
       latchRequest || stagedRequest || !logicalPM || gPanelBlanked || snapshotPin.active()) {
        reason(1u);return refused();
    }
    if(!tb_fp16::layout(width,height,stride,allocation) || memory->getLength()!=allocation ||
       native_legacy_surface_width(surface)!=width || native_legacy_surface_height(surface)!=height) {
        reason(2u);return refused();
    }
    if(repeatEnabled() && !tbScanPowered()) {
        if(!directBoot && shownSlot>=0 && shownSlot<int(kDirectSlots) &&
           directSlots[shownSlot].surface==surface && directSlots[shownSlot].memory==memory) {
            reason(64u);return refused(SameSlot);
        }
        reason(1u);return refused();
    }
    if(!tbDmaOk()){reason(4u);blocked=true;return refused();}
    TbIo io{mdp};
    if(!directBoot && (shownSlot<0 || shownSlot>=int(kDirectSlots))) {
        reason(8u);blocked=true;return refused();
    }
    const uint32_t from=directBoot?kBootIova:directSlots[shownSlot].iova;
    if(!tbCaptureBoot(io) || !tb_fp16::matches(io,from,!directBoot,bootCsc,fp16Gc())) {
        reason(16u);return refused();
    }
    flag(1u<<20);
    const int id=directSlot(surface,memory);
    if(id<0 || id>=int(kDirectSlots)){reason(32u);return refused();}
    const auto &s=directSlots[id];
    const bool again=id==shownSlot;
    if(again && !tbCanRepeat(request,surface,memory,id,from)){reason(64u);return refused(SameSlot);}
    if(!again && s.iova==from){reason(64u);return refused(SameIova);}
    if(snapshotPin.isPinnedSlot(id)){reason(64u);return refused(PinnedSlot);}
    if(s.pages!=allocation/4096 || s.ubwc.active || s.compMemory ||
       s.iova!=tb_scan::window+unsigned(id)*tb_scan::slotSize || !tbDmaOk()) {
        reason(128u);blocked=true;return refused();
    }
    flag(1u<<21);
    if(&sheng_display_standby_wait_awake)sheng_display_standby_wait_awake();
    if(repeatEnabled() && !tbScanPowered()){reason(1u);return refused();}
    uint32_t before[2];
    if(again && (!tbCanRepeat(request,surface,memory,id,from) || !tbDmaOk() ||
                 !tbReadRepeatFrames(io,before))) {
        reason(64u);return refused(SameSlot);
    }
    ensureDdrFloor();
    if(!tb_fp16::submit(io,from,!directBoot,s.iova,true,bootCsc,fp16Gc())){reason(256u);return refused();}
    // submit() always writes both pipe addresses and issues a real flush.
    // Only the sample AFTER its final barrier can be the baseline. Once a
    // flush is issued, never fall through to the copy path on a failed read.
    if(again) {
        tbRepeat.issued=true;
        const bool dmaOk=tbDmaOk();
        tbRepeat.valid=dmaOk && tbReadRepeatFrames(io,tbRepeat.frame);
        if(!tbRepeat.valid){blocked=true;reason(dmaOk?2048u:1024u);}
    }
    directBoot=false;
    noteScanTaken(request,s.memory);
    if(again)tbRepeat.seq=seqOf(request);
    native_legacy_swap_stage(1);
    inc(Submit);
    native_legacy_direct[0]=native_legacy_direct[0]+1;
    countFormat(5);
    stat(9);note(4,id,request);noteFlipDelay(request);
    shadowValid=false;pendingSlot=id;latchRequest=request;transferred=true;
    latchStart=mach_absolute_time();timedOut=false;
#if defined(KERNEL)
    {
        static uint64_t prevPresentAbs = 0;
        static uint64_t rapidFrameWindowAbs = 0;
        if (!rapidFrameWindowAbs) nanoseconds_to_absolutetime(25000000ULL, &rapidFrameWindowAbs);
        const uint64_t prevAbs = prevPresentAbs;
        prevPresentAbs = latchStart;
        if (prevAbs != 0 && latchStart > prevAbs && (latchStart - prevAbs) <= rapidFrameWindowAbs) {
            if (&tb321fu_cpufreq_frame_boost) tb321fu_cpufreq_frame_boost();
            if (&tb321fu_gpu_note_ui_frame) tb321fu_gpu_note_ui_frame();
        }
    }
#endif
    tbDpuSetVblankIrq(true);
    armLatchTimer(true);
    return true;
}

// Only in an explicit timed probe. Sample a sparse grid from a confirmed
// source. Keep the digest private and expose only cumulative boolean flags.
static __attribute__((noinline)) void tbObserveHalf(IOMemoryDescriptor *memory,uint32_t iova,uint32_t count) {
    (void)iova;
    if(tb_video::probe!=1 || !count || count>512 || (count&(count-1)))return;
    static uint32_t previous;
    uint32_t digest=0;
    bool nonBlack=false,varied=false,nonOpaque=false;
    uint64_t first=0;
    for(unsigned y=1;y<8;y+=2)for(unsigned x=1;x<8;x+=2) {
        uint64_t value=0;
        const unsigned offset=y*320*12800+x*200*8;
        if(memory->readBytes(offset,&value,8)!=8)return;
        const uint64_t rgb=value&0x7fff7fff7fffull;
        if(x==1 && y==1)first=rgb;
        nonBlack|=rgb!=0;
        varied|=rgb!=first;
        nonOpaque|=uint16_t(value>>48)!=0x3c00;
        digest=digest*31u+(uint32_t(rgb)^uint32_t(rgb>>32));
    }
    const uint32_t old=tb321fu_ipados27_source_stats();
    const uint32_t flags=1u | (nonBlack?2u:0u) | (varied?4u:0u) |
        (old && previous!=digest?8u:0u) | (nonOpaque?16u:0u);
    previous=digest;
    __atomic_fetch_or(&tb_video::sourceFlags,flags,__ATOMIC_RELAXED);
}
// Never retire on a timer alone. A delay past 50 ms disables new FP16
// submissions. Keep both mappings pinned and poll until the state is known.
__attribute__((noinline)) bool tbConfirmed(bool pending,uint64_t ns) {
    TbIo io{mdp};
    if(pendingSlot<0 || pendingSlot>=int(kDirectSlots))return false;
    if(ns>=50000000ull && !tb_video::timedOut) {
        tb_video::timedOut=true;tb_video::blocked=true;
        tb_video::inc(tb_video::Timeout);tb_video::reason(512u);
    }
    if(tb_video::repeatEnabled() && !tbDpuPowered())return false;
    if(tbRepeat.issued) {
        if(pending || directBoot || !tb_video::repeatEnabled())return false;
        if(!tbDmaOk()){tb_video::blocked=true;tb_video::reason(1024u);return false;}
        if(!tbRepeatAdvanced(io,ns))return false;
    }
    const bool exact=!pending && tb_fp16::matches(io,directSlots[pendingSlot].iova,true,tb_video::bootCsc,tb_video::fp16Gc());
    if(!exact || !tbDmaOk()) {
        if(!pending) {
            tb_video::blocked=true;
            tb_video::reason(exact?1024u:2048u);
        }
        return false;
    }
    tb_video::flag(1u<<22);
    if(tbRepeat.issued) {
        __atomic_fetch_add(&tb_video::repeatConfirmed,1u,__ATOMIC_RELAXED);
        tbRepeat={};
    }
    tb_video::latched(uint32_t(ns/1000));
    tbObserveHalf(directSlots[pendingSlot].memory,directSlots[pendingSlot].iova,tb_video::get(tb_video::Confirm));
    shownStride=tb_fp16::rgba16f.stride;
    return true;
}

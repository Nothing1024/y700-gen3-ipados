// SPDX-License-Identifier: BSD-2-Clause-Patent
// Single timed snapshot of already-published device-tree metadata. No device
// matching, mapping, clocks, firmware, power requests or property writes.
#if !defined(TB321FU_VIDEO_RESOURCES) || TB321FU_VIDEO_RESOURCES != 1
#error "Use only in the selected timed board diagnostic"
#endif
#ifndef TB_VIDEO_REGISTRY_FIXTURE
#include <libkern/c++/OSData.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSIterator.h>
#endif
namespace tb_video_resources {
enum Role : unsigned { Video,Gcc,VideoCC,Apps,Vcodec,Control,Intc,Pixel,Stream,Roles };
enum State : unsigned { Good,Plane,Bus,Layout,Limit,Snapshot,Ambiguous,Thread };
struct Report {
    unsigned state=0,n=0,dt=0,service=0,off=0,provider=0,seen=0,match=0,extra=0;
};

// These are little-endian ADT cells, not the raw big-endian Android FDT.
struct Data {
    const unsigned char *p=nullptr;
    unsigned size=0;
    bool present=false;
    Data(const OSDictionary *d,const char *key) {
        OSObject *value=d?d->getObject(key):nullptr;
        present=value!=nullptr;
        const OSData *bytes=OSDynamicCast(OSData,value);
        if (bytes && bytes->getLength()<=512) {
            size=bytes->getLength();
            p=static_cast<const unsigned char *>(bytes->getBytesNoCopy());
        }
    }
    unsigned cell(unsigned i=0) const {
        if (!p || i>=size/4) return 0;
        const unsigned char *s=p+4*i;
        return unsigned(s[0])|(unsigned(s[1])<<8)|(unsigned(s[2])<<16)|(unsigned(s[3])<<24);
    }
    uint64_t wide(unsigned i) const {return cell(i*2)|(uint64_t(cell(i*2+1))<<32);}
    unsigned single() const {return size==4?cell():0;}
    template<unsigned N> bool starts(const char (&s)[N]) const {
        return p && size>=N && !memcmp(p,s,N);
    }
    template<unsigned N> bool equal(const char (&s)[N]) const {return size==N && starts(s);}
};

struct Window {
    uint64_t child=0,physical=0,span=0;
    bool read(const OSDictionary *d) {
        const Data ranges(d,"ranges");
        if (Data(d,"#address-cells").single()!=2 || Data(d,"#size-cells").single()!=2 ||
            !ranges.p || ranges.size!=24) return false;
        child=ranges.wide(0);physical=ranges.wide(1);span=ranges.wide(2);
        return span && span<=~uint64_t(0)-child && span<=~uint64_t(0)-physical;
    }
    // Compare metadata as integers only. The actual addresses never escape.
    bool region(const OSDictionary *d,uint64_t expected,uint64_t length,unsigned tuples=1,unsigned index=0) const {
        const Data reg(d,"reg");
        if (!reg.p || reg.size!=tuples*16 || index>=tuples || reg.wide(index*2)<child ||
            reg.wide(index*2+1)!=length) return false;
        const uint64_t delta=reg.wide(index*2)-child;
        return delta<span && length<=span-delta && physical+delta==expected;
    }
};

struct Survey {
    Report out{};
    Window bus{};
    OSDictionary *node[Roles]{};
    unsigned handles[64]{},id[Roles]{};

    unsigned identify(const OSDictionary *d) {
        const Data c(d,"compatible");
        if (c.present && (!c.p || !c.size || c.p[c.size-1])) {out.state=Snapshot;return Roles;}
        if (c.starts("qcom,sm8650-vidc-v2") || c.starts("qcom,sm8650-iris")) return Video;
        if (bus.region(d,0xaa00000,0xf0000)) out.extra|=16;
        if (c.starts("qcom,pineapple-gcc")) return Gcc;
        if (c.starts("qcom,pineapple-videocc-v2")) return VideoCC;
        // GPU SMMU also lists qsmmu-v500 as a fallback. Never match that fallback.
        if (c.starts("qcom,qsmmu-v500")) return Apps;
        if (c.starts("arm,gic-v3")) return Intc;
        if (c.starts("qcom,gdsc")) {
            const Data name(d,"regulator-name");
            if (name.equal("video_cc_mvs0_gdsc")) return Vcodec;
            if (name.equal("video_cc_mvs0c_gdsc")) return Control;
        }
        return Roles;
    }
    void save(IORegistryEntry *entry,OSDictionary *dictionary,unsigned role,unsigned handle) {
        if (role==Roles || node[role]) {
            if (role!=Roles) out.state=Ambiguous;
            dictionary->release();
            return;
        }
        node[role]=dictionary;
        id[role]=handle;
        out.dt|=1u<<role;
        if (entry->IORegistryEntry::inPlane(gIOServicePlane)) out.service|=1u<<role;
        const Data status(dictionary,"status");
        if (status.present && !status.equal("okay") && !status.equal("ok")) out.off|=1u<<role;
    }
    void ordinaryContexts(IORegistryEntry *video) {
        OSIterator *it=video->IORegistryEntry::getChildIterator(gIODTPlane);
        if (!it) {out.state=Snapshot;return;}
        unsigned seen=0;
        while (OSObject *obj=it->getNextObject()) {
            if (++seen>8) {out.state=Limit;break;}
            IORegistryEntry *entry=OSDynamicCast(IORegistryEntry,obj);
            const OSSymbol *name=entry?entry->IORegistryEntry::copyName(gIODTPlane):nullptr;
            if (!name) {out.state=Snapshot;break;}
            const unsigned role=name->isEqualTo("non_secure_pixel_cb")?Pixel:
                                name->isEqualTo("non_secure_cb")?Stream:Roles;
            name->release();
            if (role==Roles) continue;
            OSDictionary *d=entry->IORegistryEntry::dictionaryWithProperties();
            if (!d) {out.state=Snapshot;break;}
            const Data c(d,"compatible");
            if (Data(d,"qcom,secure-context-bank").present ||
                !(role==Pixel?c.equal("qcom,vidc,cb-ns-pxl"):c.equal("qcom,vidc,cb-ns"))) {
                d->release();out.state=Ambiguous;break;
            }
            save(entry,d,role,0);
            if (out.state) break;
        }
        if (!it->isValid()) out.state=Snapshot;
        it->release();
    }
    void children(IORegistryEntry *root) {
        OSIterator *it=root->IORegistryEntry::getChildIterator(gIODTPlane);
        if (!it) {out.state=Snapshot;return;}
        while (OSObject *obj=it->getNextObject()) {
            if (out.n>=64) {out.state=Limit;break;}
            IORegistryEntry *entry=OSDynamicCast(IORegistryEntry,obj);
            OSDictionary *d=entry?entry->IORegistryEntry::dictionaryWithProperties():nullptr;
            if (!d) {out.state=Snapshot;break;}
            const unsigned role=identify(d);
            const Data ph(d,"phandle"),aapl(d,"AAPL,phandle");
            const unsigned handle=ph.present?ph.single():aapl.single();
            if ((ph.present || aapl.present) && (!handle || handle==~0u ||
                (aapl.present && aapl.single()!=handle))) out.state=Ambiguous;
            for (unsigned j=0;j<out.n;++j) if (handle && handle==handles[j]) out.state=Ambiguous;
            handles[out.n++]=handle;
            save(entry,d,role,handle);
            if (!out.state && role==Video) ordinaryContexts(entry);
            if (out.state) break;
        }
        if (!it->isValid() || !out.n) out.state=Snapshot;
        it->release();
    }
    bool active(unsigned role) const {return node[role] && !(out.off&(1u<<role));}
    void check(unsigned bit,bool seen,bool ok) {
        if (!seen) return;
        out.seen|=bit;
        if (ok && active(Video)) out.match|=bit;
    }
    void compare() {
        if (active(Gcc) && id[Gcc] && bus.region(node[Gcc],0x100000,0x1f4200)) {
            if (Data(node[Gcc],"#clock-cells").single()==1) out.provider|=1;
            if (Data(node[Gcc],"#reset-cells").single()==1) out.provider|=4;
        }
        if (active(VideoCC) && id[VideoCC] && bus.region(node[VideoCC],0xaaf0000,0x10000)) {
            if (Data(node[VideoCC],"#clock-cells").single()==1) out.provider|=2;
            if (Data(node[VideoCC],"#reset-cells").single()==1) out.provider|=8;
        }
        if (active(Apps) && id[Apps] && bus.region(node[Apps],0x15000000,0x100000,2) &&
            bus.region(node[Apps],0x151fe000,0x40,2,1) &&
            Data(node[Apps],"#iommu-cells").single()==2) out.provider|=16;
        if (active(Vcodec) && id[Vcodec] && bus.region(node[Vcodec],0xaaf80a4,4)) out.provider|=32;
        if (active(Control) && id[Control] && bus.region(node[Control],0xaaf804c,4)) out.provider|=64;
        if (active(Intc) && id[Intc] && Data(node[Intc],"#interrupt-cells").single()==3) out.provider|=128;
        const OSDictionary *d=node[Video];
        if (!d) return;
        check(1,Data(d,"reg").present,bus.region(d,0xaa00000,0xf0000));
        const Data clocks(d,"clocks"),clockNames(d,"clock-names"),resets(d,"resets"),resetNames(d,"reset-names");
        check(2,clocks.present || clockNames.present,(out.provider&3)==3 && clocks.size==32 &&
              clockNames.equal("gcc_video_axi0_clk\0video_cc_mvs0c_clk\0video_cc_mvs0_clk\0video_cc_mvs0_clk_src") &&
              clocks.cell()==id[Gcc] && clocks.cell(1)==0xbc && clocks.cell(2)==id[VideoCC] && clocks.cell(3)==6 &&
              clocks.cell(4)==id[VideoCC] && clocks.cell(5)==2 && clocks.cell(6)==id[VideoCC] && clocks.cell(7)==3);
        check(4,resets.present || resetNames.present,(out.provider&12)==12 && resets.size==32 &&
              resetNames.equal("video_axi_reset\0video_xo_reset\0video_mvs0c_reset\0video_mvs0_reset") &&
              resets.cell()==id[Gcc] && resets.cell(1)==0x21 && resets.cell(2)==id[VideoCC] && resets.cell(3)==7 &&
              resets.cell(4)==id[VideoCC] && resets.cell(5)==2 && resets.cell(6)==id[VideoCC] && resets.cell(7)==8);
        const Data codec(d,"vcodec-supply"),ctl(d,"iris-ctl-supply");
        check(8,codec.present,(out.provider&32) && codec.single()==id[Vcodec]);
        check(16,ctl.present,(out.provider&64) && ctl.single()==id[Control]);
        for (unsigned role=Pixel;role<=Stream;++role) {
            const Data iommu(node[role],"iommus");
            check(role==Pixel?32:64,iommu.present,(out.provider&16) && active(role) && iommu.size==12 &&
                  iommu.cell()==id[Apps] && iommu.cell(1)==(role==Pixel?0x1947u:0x1940u) && !iommu.cell(2));
        }
        const Data irq(d,"interrupts"),parent(d,"interrupt-parent");
        check(128,irq.present || parent.present,(out.provider&128) && parent.single()==id[Intc] &&
              irq.size==12 && !irq.cell() && irq.cell(1)==0xae && irq.cell(2)==4);
        if (Data(d,"power-domains").present) out.extra|=1;
        if (Data(d,"interconnects").present) out.extra|=2;
        if (Data(d,"memory-region").present) out.extra|=4;
        if (Data(d,"iommus").present) out.extra|=8;
    }
};

static Report collect() {
    if (!gIODTPlane || !gIOServicePlane) return {Plane};
    IORegistryEntry *root=IORegistryEntry::fromPath("/arm-io",gIODTPlane);
    if (!root) return {Bus};
    Survey survey{};
    OSDictionary *properties=root->IORegistryEntry::dictionaryWithProperties();
    if (!properties) survey.out.state=Snapshot;
    else {
        if (!survey.bus.read(properties)) survey.out.state=Layout;
        properties->release();
    }
    if (!survey.out.state) survey.children(root);
    root->release();
    if (!survey.out.state) survey.compare();
    for (OSDictionary *d:survey.node) if (d) d->release();
    return survey.out.state?Report{survey.out.state}:survey.out;
}
static void emit(unsigned sample,const Report &r) {
    printf("[TB321FU-VIDEO-DT] id=%u t=90 state=%u n=%u dt=%u service=%u off=%u provider=%u seen=%u match=%u extra=%u\n",
           sample,r.state,r.n,r.dt,r.service,r.off,r.provider,r.seen,r.match,r.extra);
}
static void worker(void *context,wait_result_t) {
    const unsigned sample=*static_cast<const unsigned *>(context);
    emit(sample,collect());
    thread_terminate(current_thread());
}
static void begin(unsigned sample,unsigned seconds,unsigned elapsed,bool allowed) {
    // The single board timer is the only caller. No wait on that thread.
    static unsigned selected=0;
    if (selected || !allowed || !sample || sample>99999999 || seconds!=120 || elapsed!=90) return;
    selected=sample;
    thread_t thread=nullptr;
    if (kernel_thread_start(worker,&selected,&thread)==KERN_SUCCESS) thread_deallocate(thread);
    else emit(sample,{Thread});
}
}

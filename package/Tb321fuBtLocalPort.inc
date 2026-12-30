// SPDX-License-Identifier: BSD-2-Clause-Patent
// One command to the local controller. No HCI Reset, address, download,
// pairing, discovery or radio commands. The data register is write-only here.
#if TB321FU_BT_CAPS && !TB321FU_BT_POST
#error Local capabilities require post-patch queries
#endif
struct BtLocalPort {
    BtMux &pins;
    unsigned sequence=0,flowWrites=0;
#if TB321FU_BT==11
    unsigned length=5;
#endif
    bool receiving=false;
#if TB321FU_BT_INFO || TB321FU_BT_POST
    const unsigned index;
    explicit BtLocalPort(BtMux &p,unsigned i=0):pins(p),index(i){
#if TB321FU_BT_POST
        if(i)length=4;
#endif
    }
#else
    explicit BtLocalPort(BtMux &p):pins(p){}
#endif
    unsigned get(unsigned off)const{return pins.fifo.get(off);}
    void delay(){pins.fifo.delay();}
    bool active()const{
        using namespace tb_uart;
        if(!pins.bound() || get(loop) || get(0xe1c) || get(0x258))return false;
        for(unsigned i=0;i<4;++i)if(pins.cfg(i)!=tb_bt_lines::target[i])return false;
        for(unsigned i=0;i<fields;++i){
            if(offsets[i]==0x2ac){
                if(get(0x2ac)!=0x80000000u)return false;
#if TB321FU_BT==11
            }else if(offsets[i]==0x270){
#if TB321FU_BT_POST
                if(length==4 && index>=1 && index<=tb_bt_version::maxInfo){
                    if(get(0x270)!=4)return false;
                    continue;
                }
#if TB321FU_BT_IBS
                if(index==tb_bt_ibs::slot){
                    if((length!=5 && length!=1) || get(0x270)!=length)return false;
                    continue;
                }
#endif
                if(index)return false;
#endif
                if((length!=5 && length!=249 && length!=178) || get(0x270)!=length)return false;
#endif
            }else if(get(offsets[i])!=desired[i])return false;
        }
        return true;
    }
    bool cts()const{return active() && (get(0x908)&2)==0;}
    bool held()const{return active() && !receiving && pins.held() && pins.io(1)==1;}
    bool flow(bool allow){
        if(!active())return false;
        if(!allow && !receiving && pins.io(1)==1)return true;
        if(allow && (receiving || sequence!=1 || flowWrites ||
           tb_uart::commands(get(tb_uart::status))!=tb_uart::actS || !cts()))return false;
        pins.fifo.base[0x2ac/4]=allow?0x80000001:0x80000002;
        __asm__ volatile("dsb sy" ::: "memory");
        ++flowWrites;
        receiving=allow;
        // Direction command bits are not latched (sample 68602348).
        // Verify the pad itself after each request.
        for(unsigned n=0;n<25;++n){
            delay();
            if(!active())return false;
            if(pins.io(1)==unsigned(!allow))return true;
        }
        return false;
    }
    bool action(unsigned off,unsigned value){
        using namespace tb_uart;
#if TB321FU_BT_POST
        if(off==txf && index){
            if(length!=4 || sequence!=2 || index>tb_bt_version::maxInfo ||
               value!=tb_bt_version::infoWord(index))return false;
        }else
#endif
#if (TB321FU_BT==9 || TB321FU_BT==11)
        if(off==txf){
#if TB321FU_BT==11
            if(length!=5)return false;
#endif
            if(!((sequence==2 && value==tb_bt_version::request) ||
                 (sequence==3 && value==tb_bt_version::query)))return false;
        }else
#elif TB321FU_BT_INFO
        if(off==txf){
            if(sequence!=2 || index>tb_bt_version::maxInfo || value!=tb_bt_version::infoWord(index))return false;
        }else
#endif
        if(!trafficWrite(off,value))return false;
        if(!active())return false;
        const unsigned flags=commands(get(status));
        if(off==sc || off==mc || off==txf){
            const unsigned pending=(off==txf && sequence==3 && (TB321FU_BT==9 || TB321FU_BT==11))?1:0;
            if(!cts() || get(rxs) || get(txs)>pending || pins.io(1)!=unsigned(!receiving))return false;
            if(off==sc && (sequence || !held() || flags || get(ms) || get(ss)))return false;
            if(off==mc && (sequence!=1 || flags!=actS || !receiving))return false;
            if(off==txf && (flags!=(actS|actM) || !receiving))return false;
#if TB321FU_BT==8 && !TB321FU_BT_INFO
            if(off==txf && (sequence!=2 || value!=tb_bt_version::request))return false;
#endif
            ++sequence;
        }else if(off==ms+8 || off==ss+8){
            if(!sequence || flags || get(off-8)!=value)return false;
        }else if(off==mc+4 || off==sc+4){
            if((off==mc+4?sequence<2:!sequence) || get(off-4)!=cmd ||
               !(flags&(off==mc+4?actM:actS)))return false;
        }else return false;
        pins.fifo.base[off/4]=value;
        __asm__ volatile("dsb sy" ::: "memory");
        return true;
    }
};
tb_bt_version::Local btLocal{};
unsigned btSequence=0,btFlows=0;
#if TB321FU_BT==11
#include "Tb321fuBtDownloadPort.inc"
#endif
#if TB321FU_BT_INFO || TB321FU_BT_POST
tb_bt_version::LocalInformation btInfo{};
#if TB321FU_BT_CAPS
#include "Tb321fuBtCaps.inc"
#endif
#if TB321FU_BT_H4
#include "Tb321fuBtH4Port.inc"
#endif
#if TB321FU_BT_LIMITS
tb_bt_version::LocalLimits btLimits{};
#endif
static int queryController(BtMux &pins){
#if TB321FU_BT_POST
    if(!btPatched.ready || !btPatched.tx.closed || btPatched.tx.abort || btPatched.tx.discard ||
       !btTransfer.acknowledged || !btTransfer.closed || btTransfer.completed!=tb_bt_patch::frames ||
       !tb_bt_patch::identity(btPatched.rx.id,tb_bt_patch::version))return 150;
#else
    const auto &id=btLocal.rx.id;
    if(!btLocal.ready || !btLocal.tx.closed || btSequence!=3 || btFlows!=2 ||
       id.company!=0x1d || id.hci!=12 || id.revision!=0 || id.lmp!=12 || id.sub!=0x43fb)return 150;
#endif
#if TB321FU_BT_CAPS
    return btCaps.run(pins);
#else
    BtLocalPort features(pins,1),buffers(pins,2),commands(pins,3);
    if(!btInfo.read<1>(features,btInfo.features))return 151;
    if(!btInfo.read<2>(buffers,btInfo.buffers))return 152;
    if(!btInfo.read<3>(commands,btInfo.supported))return 153;
#if TB321FU_BT_LE
    if(!btInfo.leAllowed())return 154;
    BtLocalPort localLE(pins,4),localPackets(pins,5);
    if(!btInfo.leRead<4>(localLE,btInfo.leFeatures))return 155;
    if(!btInfo.leRead<5>(localPackets,btInfo.leBuffers))return 156;
#endif
#if TB321FU_BT_H4
    return runH4(pins);
#elif TB321FU_BT_LIMITS
    return btLimits.run<BtLocalPort>(pins,btInfo);
#else
    return 0;
#endif
#endif
}
#endif
#if TB321FU_BT_POST
struct PostWidth {
    unsigned changed=0,restored=0;
    int result=0;
    static bool idle(const BtLocalPort &p){
        using namespace tb_uart;
        return p.held() && !p.get(status) && !p.get(txs) && !p.get(rxs) && !p.get(ms) && !p.get(ss);
    }
    int run(BtMux &pins){
        if(changed || restored || result || !btPatched.ready || !btPatched.tx.closed ||
           !tb_bt_patch::identity(btPatched.rx.id,tb_bt_patch::version))return 157;
        BtLocalPort version(pins),local(pins,1);
        if(!idle(version) || !version.cts())return 158;
        // Issue no new transfer during either length transition. Both ports
        // check all inherited settings, the pad directions and their own length.
        BtPatchPort control(pins,btTransfer);
        control.put(0x270,4);
        if(version.get(0x270)==5)return 159;
        if(!idle(local))return 160;
        changed=1;
        result=queryController(pins);
        if(!idle(local))return 161;
        control.put(0x270,5);
        if(!idle(version))return 162;
        restored=1;
#if TB321FU_BT_CAPS
        if(!result)result=btCaps.finish(version,control);
#endif
        return result;
    }
};
PostWidth btPost{};
#if TB321FU_BT_IBS
#include "Tb321fuBtIbsPort.inc"
#endif
#endif
static int readLocal(BtMux &pins){
    BtLocalPort port(pins);
    if(btSignals.live!=14 || !port.held() || !port.cts())return 90;
    int outcome=btLocal.run(port);
    btSequence=port.sequence;btFlows=port.flowWrites;
#if TB321FU_BT==11
    if(!outcome)outcome=loadPatch(pins);
#if TB321FU_BT_POST
    if(!outcome)outcome=btPost.run(pins);
#if TB321FU_BT_CAPS
    btCaps.retire(outcome);
#endif
#if TB321FU_BT_IBS
    if(!outcome)outcome=observeIbs(pins);
#endif
#endif
#elif TB321FU_BT_INFO
    if(!outcome)return queryController(pins);
#endif
    return outcome;
}
static void reportLocal(){
#if TB321FU_BT==11
    reportPatch();
#if TB321FU_BT_POST
    printf("[TB321FU-BT-POST] patch=%x widths=%u/%u rc=%d waited=%u stop=%u\n",btPatched.rx.id.patch,
           btPost.changed,btPost.restored,btPost.result,btTransfer.deferred,btTransfer.stopPolls);
    const auto &rcx=btTransfer.engine.rxCancel;
    const auto &rax=btTransfer.engine.rxAbort;
    printf("[TB321FU-BT-STOP] cancel=%u/%u/%x/%x/%x abort=%u/%u/%x/%x/%x\n",
           rcx.seen,rcx.polls,rcx.hw,rcx.irq,rcx.rx,
           rax.seen,rax.polls,rax.hw,rax.irq,rax.rx);
#endif
#endif
#if TB321FU_BT_INFO || TB321FU_BT_POST
    const auto &f=btInfo.features;
    const auto &b=btInfo.buffers;
    const auto &c=btInfo.supported;
    printf("[TB321FU-BT-INFO] done=%u sizes=%u/%u/%u polls=%u/%u/%u features=%u acl=%u/%u commands=%u\n",
           btInfo.completed,f.tx.got,b.tx.got,c.tx.got,f.wait,b.wait,c.wait,
           f.rx.id.bits(),btInfo.mtu(),btInfo.packets(),c.rx.id.bits());
#if TB321FU_BT_LE
    const auto &le=btInfo.leFeatures;
    const auto &buf=btInfo.leBuffers;
    printf("[TB321FU-BT-LE] allowed=%u done=%u sizes=%u/%u polls=%u/%u features=%u acl=%u/%u\n",
           btInfo.leAllowed(),btInfo.leReads,le.tx.got,buf.tx.got,le.wait,buf.wait,le.rx.id.bits(),
           btInfo.leMtu(),btInfo.lePackets());
#if TB321FU_BT_LIMITS
    const auto &l=btLimits;
    printf("[TB321FU-BT-LIMITS] allowed=%x done=%x bytes=%u polls=%u/%u states=%x/%x lists=%u/%u "
           "data=%u/%u/%u/%u adv=%u/%u\n",l.allowed,l.done,l.bytes,l.polls,l.peak,
           l.statesLow(),l.statesHigh(),l.accepts(),l.resolves(),l.txOctets(),l.txTime(),l.rxOctets(),
           l.rxTime(),l.advertising(),l.setCount());
#elif TB321FU_BT_IBS
    reportIbs();
#elif TB321FU_BT_H4
    reportH4();
#elif TB321FU_BT_CAPS
    btCaps.report();
#endif
#endif
#endif
    const auto &t=btLocal.tx;
    const auto &r=btLocal.rx;
    const auto &v=r.id;
    printf("[TB321FU-BT-CMD] rc=%d step=%u sent=%u got=%u seq=%u flow=%u polls=%u abort=%u discard=%u closed=%u\n",
           t.result,t.step,t.sent,t.got,btSequence,btFlows,btLocal.wait,t.abort,t.discard,t.closed);
    printf("[TB321FU-BT-REPLY] hw=%x irq=%x/%x fifo=%x/%x raw=%x rx=%u/%u/%u reason=%u busy=%x/%x/%x\n",
           t.hw,t.m,t.s,t.depth,t.raw,r.status,r.pieces,r.words,v.used,r.invalid,t.wrx,t.wtx,t.firstUnexpected);
#if (TB321FU_BT==9 || TB321FU_BT==11)
    printf("[TB321FU-BT-SOC] valid=%u product=%x patch=%x rom=%x soc=%x extra=%x\n",
           btLocal.ready,v.product,v.patch,v.rom,v.soc,v.used>=9?unsigned(v.bytes[8]):0x100u);
#else
    printf("[TB321FU-BT-VERSION] valid=%u hci=%x rev=%x lmp=%x company=%x sub=%x\n",
           btLocal.ready,v.hci,v.revision,v.lmp,v.company,v.sub);
#endif
}

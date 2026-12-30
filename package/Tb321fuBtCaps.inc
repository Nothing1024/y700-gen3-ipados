// SPDX-License-Identifier: BSD-2-Clause-Patent
// One local post-patch visit. All wire operations stay inside the original
// typed LocalRead and BtLocalPort, including RX teardown on failure.
#if TB321FU_BT_CAPS!=1 || TB321FU_BT!=11 || TB321FU_BT_POWER!=11 || TB321FU_WCN_POWER!=3 || \
    TB321FU_BT_POST!=1 || TB321FU_BT_LE!=1 || TB321FU_BT_INFO || TB321FU_BT_H4 || \
    TB321FU_BT_PASSIVE || TB321FU_BT_LIMITS || TB321FU_BT_IBS || TB321FU_BT_FAST || defined(TB321FU_LPASS)
#error Local capabilities require an isolated Hamilton post-patch profile
#endif
#include "Tb321fuLocalHci.h"
struct BtCaps {
    using Read=tb_local_hci::Read;
    using Write=tb_local_hci::Write;
    using Action=tb_local_hci::Action;
    // Only one instance and one synchronous worker per boot. No callbacks
    // survive this visit. LocalHci refuses a second begin on the instance.
    static constexpr unsigned token=1;
private:
    tb_local_hci::LocalHci hci{};
public:
    unsigned start=0,elapsed=0,peak=0,support=0,le=0,closed=0,aborts=0,dropped=0;
    int result=-1;
    tb_local_hci::Capabilities capabilities()const{
        return !result?hci.result():tb_local_hci::Capabilities{};
    }
    // Core 5.4, Vol 4 E 6.27. Octets and bits are zero based.
    static unsigned commands(const uint8_t *c){
        return ((c[14]>>5)&1) | ((c[14]>>7)&1)<<1 | ((c[25]>>2)&1)<<2 |
               ((c[25]>>1)&1)<<3 | ((c[14]>>6)&1)<<4 | ((c[41]>>5)&1)<<5 |
               ((c[35]>>3)&1)<<6 | ((c[28]>>3)&1)<<7;
    }
    // Core 5.4, Vol 6 B 4.6. The peer and host are not tested here.
    static unsigned features(const uint8_t *f){
        return (f[0]&1) | ((f[0]>>5)&1)<<1 | (f[1]&1)<<2 |
               ((f[1]>>3)&1)<<3 | ((f[3]>>4)&3)<<4;
    }
    template<unsigned Slot,Read Q> bool take(BtMux &pins,const BtPatchPort &timer,
                                           tb_bt_version::InfoRead<Slot> &q){
        static_assert(tb_bt_version::infoWord(Slot)==(1u|(tb_local_hci::opcode(Q)<<8)) &&
                      tb_bt_version::InfoRead<Slot>::completeBytes==tb_local_hci::size(Q),
                      "immutable request and response length");
        BtLocalPort port(pins,Slot);
        const unsigned before=timer.now();
        const auto id=hci.offer(token,before,port.held() && port.cts());
        if(!id || id.query!=Q || id.sequence!=closed+1 || closed>=5 ||
           (Slot>=4 && (!btInfo.leAllowed() || btInfo.leReads!=Slot-4)))return false;
        const int rc=q.run(port);
        const auto &t=q.tx;
        const auto &frame=q.rx.id;
        const unsigned after=timer.now();
        aborts+=t.abort;dropped+=t.discard;
        if(rc || t.result || !q.ready || !t.closed || t.abort || t.discard ||
           t.sent!=4 || t.got!=q.completeBytes || q.wait<1 || q.wait>1200 ||
           port.flowWrites!=2 || port.sequence!=3 || !port.held() || !frame.parse()){
            (void)hci.settle(id,Write::uncertain,after);
            return false;
        }
        if(!hci.settle(id,Write::accepted,after) ||
           !hci.receive(token,after,frame.bytes,sizeof(frame.bytes)))return false;
        ++closed;
        if(after-before>peak)peak=after-before;
        if(Slot<=3)++btInfo.completed;
        else ++btInfo.leReads;
        return true;
    }
    int run(BtMux &pins){
        if(result!=-1 || btInfo.completed || btInfo.leReads || pins.fifo.param!=0x20302864u ||
           btTransfer.engine.abort || btTransfer.engine.discard || btTransfer.restored!=1)return result=201;
        BtPatchPort timer(pins,btTransfer);
        start=timer.now();
        if(!hci.begin(token,start,btPatched.rx.id.bytes[3]))return result=201;
        if(!take<3,Read::commands>(pins,timer,btInfo.supported))return result=202;
        support=commands(btInfo.supported.rx.id.bytes+7);
        // This board profile requires the complete pair of LE queries.
        // Missing support is terminal, before any other query is attempted.
        if((support&15)!=15)return result=203;
        if(!take<1,Read::features>(pins,timer,btInfo.features))return result=204;
        if(!take<2,Read::buffers>(pins,timer,btInfo.buffers))return result=205;
        if(!take<4,Read::leFeatures>(pins,timer,btInfo.leFeatures))return result=206;
        if(!take<5,Read::leBuffers>(pins,timer,btInfo.leBuffers))return result=207;
        const auto c=hci.statistics();
        if(hci.action()!=Action::release || c.offered!=5 || c.sent!=5 || c.replies!=5 ||
           c.input!=125 || c.grants || c.retries || closed!=5)return result=208;
        result=209; // No success until the owner has restored the UART width.
        return 0;
    }
    int finish(const BtLocalPort &version,const BtPatchPort &timer){
        using namespace tb_uart;
        if(result!=209 || !version.held() || version.length!=5 || version.get(0x270)!=5)return result=209;
        const unsigned now=timer.now();
        elapsed=now-start;
        const tb_local_hci::Release evidence{
            version.active(),!version.get(rxs),
            !version.get(status) && !version.get(txs) && !version.get(ms) && !version.get(ss),
            version.held() && version.get(0x270)==5 && closed==5,aborts,dropped};
        if(!hci.release(token,now,evidence))return result=210;
        const auto cap=hci.result();
        const bool shared=!btInfo.leMtu() && !btInfo.lePackets();
        if(cap.readMask!=31 || cap.commandBits!=btInfo.supported.rx.id.bits() ||
           cap.featureBits!=btInfo.features.rx.id.bits() || cap.leFeatureBits!=btInfo.leFeatures.rx.id.bits() ||
           cap.aclBytes!=btInfo.mtu() || cap.aclPackets!=btInfo.packets() || cap.shared!=shared ||
           cap.leBytes!=(shared?btInfo.mtu():btInfo.leMtu()) ||
           cap.lePackets!=(shared?btInfo.packets():btInfo.lePackets()))return result=211;
        le=features(btInfo.leFeatures.rx.id.bytes+7);
        return result=0;
    }
    // The sole owner has returned from PostWidth. A failed visit cannot
    // authorize any pending software offer or a second transaction.
    void retire(int ownerResult){
        if(!ownerResult || result==-1)return;
        if(result==209 || !result)result=ownerResult;
        (void)hci.removed(token);
    }
    void report()const{
        printf("[TB321FU-BT-CAPS] rc=%d done=%u support=%02x le=%02x ms=%u peak=%u\n",
               result,closed,support,le,elapsed,peak);
    }
};
BtCaps btCaps{};

// SPDX-License-Identifier: BSD-2-Clause-Patent
// Include after the existing BT-only pin port. No hardware requests here.
// All data below already belong to the local worker or its final snapshot.
#if TB321FU_BT_PASSIVE!=1 || TB321FU_BT_H4!=1 || TB321FU_BT_POWER!=11 || TB321FU_WCN_POWER!=3 || \
    TB321FU_BT_POST!=1 || TB321FU_BT_LE!=1 || defined(TB321FU_BT) || TB321FU_BT_FAST || \
    TB321FU_BT_LIMITS || TB321FU_BT_IBS || TB321FU_BT_INFO || defined(TB321FU_LPASS)
#error Passive inventory requires an isolated 120 s Hamilton H4 profile
#endif
#include "Tb321fuBtPassiveObservation.h"
#include "Tb321fuBtPassivePort.inc"
namespace {
tb_bt_passive::Observation btPrevious{};
static void btPassiveSample(unsigned seconds,unsigned elapsed,const Snapshot &s){
    if(seconds!=120 || elapsed!=100)return;
    // Power callback, 15 restored votes, final rail verification, controller
    // handback and idle phase 3 all precede publication of result 1.
    const int result=__atomic_load_n(&queryResult,__ATOMIC_ACQUIRE);
    if(result!=1)return;
    const auto &f=btFifoResult;
    const auto &rate=btSourceTest;
    const auto &clk=btObs.clock;
    const bool quiet=s.idle() && s.cmd==0x80000000 && s.source==0x100000 &&
                     !s.ma && !s.sa && tb_bt_en::quiet(tb_bt_en::levels(s.pin+4,s.io+4));
    const bool pins=btSignals.restored && btSignals.set==4 && btSignals.dropped==4 &&
                    !btSignals.bad && btSignals.final==btSignals.first && btSignals.first==12;
    const bool serial=!f.result && f.param==0x20302864u && f.handoff && f.finish &&
                      !f.am && !f.as && !f.after && !f.txs && !f.rxs && f.config.restored &&
                      f.config.seen==tb_uart::fields && f.config.writes==15 && f.config.writes==f.config.undone &&
                      !f.config.bad && !btUnknown && !btDifferences && !btPost.result &&
                      btPost.changed==1 && btPost.restored==1;
    const bool clock=!btObs.result && clk.restored && clk.stage==3 && clk.prior==tb_bt::coldVote &&
                     btObs.finalVote==clk.prior && s.vote[2]==clk.prior && !rate.probe && !rate.bad &&
                     rate.restored && rate.applied==4 && rate.undo==4 && rate.updates==2 &&
                     !btRateFinal[0] && btRateFinal[1]==s.source && !btRateFinal[2] &&
                     !btRateFinal[3] && !btRateFinal[4];
    const bool power=result==1 && s.stage==1 && s.pin[1]==tb_bt_en::input && !s.io[1] &&
                     !tb_bt_en::wireBus;
    const tb_bt_passive::Gate gate{seconds,elapsed,result,quiet,pins,serial,clock,power};
    BtPassivePort source;
    (void)btPrevious.record(gate,btH4,btInfo,source);
}
static void btPassiveReport(){
    const auto h=btPrevious.history();
    if(!h.verified())return;
    const auto i=btPrevious.inventory();
    if(!i.consistent())return;
    printf("[TB321FU-BT-REGISTRY] t=100 masks=%02x%02x%02x%02x%02x%02x\n",
           i.checked,i.symbols,i.registered,i.observed,i.multiple,i.unknown);
}
}

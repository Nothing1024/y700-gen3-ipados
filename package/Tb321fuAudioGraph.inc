// SPDX-License-Identifier: BSD-2-Clause-Patent
// Calls between the dedicated sleepable worker and the ADSP message handler.
// Hold the spin lock only for state updates. Never send or sleep with it held.
struct GraphReply {
    uint32_t expected,op,token,source,target,route,size,header,payload,result,status;
};
struct GraphStatus {
    GraphReply record[7];
    unsigned records;
    int stage;
    unsigned mode,token,waiting,attempts,answers,mask,failed,timeouts,other;
    uint32_t value,firstError,firstOther,source;
    tb_audio::Step step;
    bool message(const uint8_t *bytes,unsigned length) {
        if(!mode || !attempts)return false;
        if(bytes && length<=GPR_MAX_PACKET && records<7) {
            GprPacket p={};
            if(!gpr_decode(bytes,length,&p)) {
                auto &r=record[records++];
                r.expected=waiting?token:0;r.op=p.opcode;r.token=p.token;
                r.source=p.src_port;r.target=p.dst_port;
                r.route=(uint32_t(bytes[7])<<24)|(uint32_t(bytes[6])<<16)|(p.src_domain<<8)|p.dst_domain;
                r.size=length;r.header=p.header_bytes;r.payload=p.payload_bytes;
                gpr_basic_result(&p,&r.result,&r.status);
            }
        }
        uint32_t v=0;
        if(waiting && tb_audio::completion(bytes,length,step,token,v)){
            if(!v)mask|=1u<<unsigned(step);
            else if(!failed){failed=1+unsigned(step);firstError=v;}
            ++answers;
            value=v;
            waiting=0;
        } else {
            GprPacket p={};
            ++other;
            if(!firstOther && bytes && length<=GPR_MAX_PACKET &&
               !gpr_decode(bytes,length,&p)){
                firstOther=p.opcode;
                source=p.src_port;
            }
        }
        return true;
    }
};
GraphStatus graph;

bool exchange(tb_audio::Step step) {
    uint8_t bytes[GPR_MAX_PACKET]={};
    IOSimpleLockLock(lock);
    if(!data.online || data.down || graph.waiting || graph.attempts>=7) {
        IOSimpleLockUnlock(lock);
        return false;
    }
    graph.step=step;
    graph.token=0x100+unsigned(step);
    graph.value=~0u;
    graph.waiting=1;
    ++graph.attempts;
    const unsigned token=graph.token;
    IOSimpleLockUnlock(lock);
    unsigned n=tb_audio::command(bytes,sizeof bytes,step,token,graph.mode==3);
    bool issued=n && !sheng_adsp_send(channel,bytes,n);
    for(unsigned i=0;issued && i<150;++i) {
        IOSleep(10);
        IOSimpleLockLock(lock);
        bool wait=graph.waiting && data.online;
        bool success=!graph.waiting && !graph.value;
        IOSimpleLockUnlock(lock);
        if(!wait)return success;
    }
    IOSimpleLockLock(lock);
    bool success=issued && !graph.waiting && !graph.value;
    if(!success) {
        if(issued && graph.waiting)++graph.timeouts;
        if(!graph.failed){graph.failed=unsigned(step)+1;graph.firstError=issued?~0u:~1u;}
    }
    graph.waiting=0;
    IOSimpleLockUnlock(lock);
    return success;
}
int exerciseGraph(){
    using Step=tb_audio::Step;
    if(!exchange(Step::Open))return -1;
    int result=7;
    if(!exchange(Step::Transform))result=-2;
    else if(!exchange(Step::Format))result=-3;
    else if(graph.mode>=2 && !startBuffers())result=-8;
    else if(!exchange(Step::Prepare))result=-4;
    else if(!exchange(Step::Start))result=-5;
    else {
        if(graph.mode>=2 && !transferBuffers())result=-9;
        if(!exchange(Step::Stop) && result>0)result=-6;
    }
    const bool closed=exchange(Step::Close);
    if(!closed && result>0)result=-7;
    if(graph.mode>=2 && loop.started && !finishBuffers(closed) && result>0)result=-10;
    return result;
}
void graphReport(const GraphStatus &g) {
    if(g.mode && g.stage!=7)for(unsigned i=0;i<g.records;++i) {
        const auto &r=g.record[i];
        printf("[TB321FU-AUDIO-REPLY] n=%u expected=%x op=%x token=%x src=%x dst=%x route=%x size=%u hdr=%u payload=%u for=%x status=%x\n",
               i,r.expected,r.op,r.token,r.source,r.target,r.route,r.size,r.header,r.payload,r.result,r.status);
    }
    if(g.mode)printf("[TB321FU-AUDIO-GRAPH] stage=%d sent=%u replies=%u mask=%x failed=%u status=%x timeouts=%u other=%u opcode=%x src=%x\n",
        g.stage,g.attempts,g.answers,g.mask,g.failed,g.firstError,g.timeouts,g.other,g.firstOther,g.source);
}

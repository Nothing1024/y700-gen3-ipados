// SPDX-License-Identifier: BSD-2-Clause-Patent
// One bounded transaction. The inline requests and responses refer to
// separate buffers; neither endpoint is a physical source or sink.
struct LoopStatus {
    tb_audio::Buffers buffers;
    tb_audio::Comparison comparison;
    tb_audio::q23::Report streamReport;
    bool streaming=false;
    unsigned started=0,completed=0,delivered=0,misses=0,other=0;
    uint32_t rejectedOp=0,rejectedSrc=0,rejectedToken=0,rejectedSize=0;
    uint32_t target=0,route=0,header=0,answer=0,error=0;
    int setup=0;
    bool message(const uint8_t *bytes,unsigned length) {
        if(!started || completed)return false;
        if(buffers.accept(bytes,length))return true;
        if(bytes && length<=GPR_MAX_PACKET) {
            GprPacket p={};
            if(!gpr_decode(bytes,length,&p) && p.token>=tb_audio::mapToken && p.token<0x300) {
                if(!other) {
                    rejectedOp=p.opcode;rejectedSrc=p.src_port;
                    rejectedToken=p.token;rejectedSize=length;
                    target=p.dst_port;header=p.header_bytes;
                    route=tb_audio::le32(bytes+4);
                    gpr_basic_result(&p,&answer,&error);
                }
                ++other;
                return true;
            }
        }
        return false;
    }
};
LoopStatus loop;

bool sendPacket(uint32_t token) {
    using namespace tb_audio;
    uint8_t buffer[80]={};
    if(!ram.owned())return false;
    IOSimpleLockLock(lock);
    auto &s=loop.buffers;
    const bool clean=!loop.streaming || token==unmapToken || (!s.bad && !loop.other);
    const uint32_t n=data.online && !data.down && clean?
        encodeBuffer(buffer,sizeof buffer,token,s.handle,s.batch):0;
    if(n) {
        if(token==mapToken)s.mapPending=1;
        if(token==unmapToken)s.unmapPending=1;
        if(token>=outputToken && token<outputToken+slotCount)s.issued|=1u<<(token-outputToken);
        if(token>=inputToken && token<inputToken+slotCount)s.sent|=1u<<(token-inputToken);
    }
    IOSimpleLockUnlock(lock);
    return n && !sheng_adsp_send(channel,buffer,n);
}
bool mapRequest(bool release) {
    using namespace tb_audio;
    if(!sendPacket(release?unmapToken:mapToken))return false;
    for(unsigned k=0;k<100;++k) {
        IOSleep(10);
        IOSimpleLockLock(lock);
        const auto &s=loop.buffers;
        const bool replied=release?s.unmapped:s.reserved;
        const bool ok=release?!s.unmapStatus:(s.handle && !s.mapStatus);
        const bool online=data.online;
        IOSimpleLockUnlock(lock);
        if(replied || !online)return replied && ok;
    }
    IOSimpleLockLock(lock);++loop.misses;IOSimpleLockUnlock(lock);
    return false;
}
bool startBuffers() {
    const int result=ram.begin(loop.buffers.wide,loop.streaming);
    IOSimpleLockLock(lock);
    loop.setup=result;
    if(result==1)loop.started=1;
    IOSimpleLockUnlock(lock);
    return result==1 && mapRequest(false);
}
bool transferBatch(unsigned &remaining) {
    using namespace tb_audio;
    for(unsigned n=0;n<slotCount;++n)if(!sendPacket(outputToken+n))return false;
    for(unsigned n=0;n<slotCount;++n)if(!sendPacket(inputToken+n))return false;
    for(unsigned k=0;k<200 && remaining;++k) {
        --remaining;
        IOSleep(10);
        IOSimpleLockLock(lock);
        const auto &s=loop.buffers;
        const bool ok=data.online && !s.bad && !loop.other;
        const bool done=s.received==15 && s.returned==15;
        if(ok && done && !loop.streaming)loop.delivered=1;
        IOSimpleLockUnlock(lock);
        if(!ok || done)return ok;
    }
    IOSimpleLockLock(lock);++loop.misses;IOSimpleLockUnlock(lock);
    return false;
}
bool transferBuffers() {
    using namespace tb_audio;
    unsigned remaining=loop.streaming?500:200;
    if(!loop.streaming)return transferBatch(remaining);
    // One graph and mapping for all batches. A stale or partial response
    // prevents reuse. Do not hold the channel lock during cache operations,
    // sample conversion, byte comparisons, packet sends or sleeps.
    uint64_t start=mach_absolute_time();
    for(unsigned batch=0;batch<streamBatches;++batch) {
        if(!remaining) {
            IOSimpleLockLock(lock);++loop.misses;IOSimpleLockUnlock(lock);
            return false;
        }
        if(!transferBatch(remaining))return false;
        IOSimpleLockLock(lock);
        const auto b=loop.buffers;
        const bool clean=data.online && !data.down && !loop.other;
        IOSimpleLockUnlock(lock);
        if(!clean || b.batch!=batch || !b.complete() || !ram.readback())return false;
        Comparison result;
        result.compareWith(ram.data,b,[batch](unsigned i){return q23::expected(batch,i);});
        tb_audio_match excerpt={};
        if(batch==TB_AUDIO_REF_BATCH) {
            const uint8_t *outputPage=ram.data+slotCount*stride;
            for(unsigned j=0;j<TB_AUDIO_REF_WORDS;++j)
                tb_audio_ref_append(&excerpt,le32(outputPage+4*j));
        }
        const uint64_t end=mach_absolute_time();
        uint64_t elapsed=0;
        absolutetime_to_nanoseconds(end-start,&elapsed);
        start=end;
        const bool last=batch+1==streamBatches;
        IOSimpleLockLock(lock);
        if(batch==TB_AUDIO_REF_BATCH)loop.streamReport.excerpt=excerpt;
        const bool ok=data.online && !data.down && !loop.other &&
            loop.streamReport.record(b,result,ram.fixture.calls,elapsed) &&
            (batch!=TB_AUDIO_REF_BATCH || (excerpt.hash==TB_AUDIO_REF_HASH && !excerpt.diff)) &&
            (last || loop.buffers.advance());
        if(ok && last)loop.delivered=1;
        IOSimpleLockUnlock(lock);
        if(!ok || last)return ok;
        if(!ram.refill(batch+1))return false;
    }
    return false;
}
bool finishBuffers(bool closed) {
    IOSimpleLockLock(lock);
    const bool mapped=loop.buffers.handle!=0;
    const bool rejected=loop.buffers.reserved && loop.buffers.mapStatus && !mapped;
    IOSimpleLockUnlock(lock);
    const bool released=closed && (rejected || (mapped && mapRequest(true)));
    const bool stopped=ram.finish(released);
    IOSimpleLockLock(lock);
    loop.completed=stopped?1:0;
    const auto b=loop.buffers;
    IOSimpleLockUnlock(lock);
    tb_audio::Comparison diff;
    if(stopped) {
        if(loop.streaming && b.batch+1<tb_audio::streamBatches)
            diff.compareWith(ram.data,b,[&b](unsigned i){return tb_audio::q23::expected(b.batch,i);});
        else diff.compare(ram.data,b);
    }
    IOSimpleLockLock(lock);
    loop.comparison=diff;
    IOSimpleLockUnlock(lock);
    return stopped && !b.bad && b.returned==15 && b.received==15 && diff.exact() &&
        (!loop.streaming || loop.streamReport.batches==tb_audio::streamBatches);
}
void loopReport(const LoopStatus &r) {
    const auto &b=r.buffers;
    if(b.wide)printf("[TB321FU-AUDIO-Q23] rate=48000 width=24 word=32 channels=2 frames=%u blocks=%u bytes=%u\n",
                     tb_audio::period/tb_audio::frameSize(true),tb_audio::slotCount,tb_audio::period);
    const auto &c=r.comparison;
    printf("[TB321FU-AUDIO-RAM] setup=%d start=%u done=%u mapped=%u mapstatus=%x unmap=%u status=%x restored=%u idle=%u fsr=%x gfsr=%x far=%x ack=%x\n",
        r.setup,r.started,r.completed,b.handle?1u:0u,b.mapStatus,b.unmapped,b.unmapStatus,
        ram.bank.restored,ram.idle,ram.fault,ram.globalFault,ram.addressFault,b.unmapClient);
    printf("[TB321FU-AUDIO-PCM] tx=%x/%x rx=%x/%x ready=%u bad=%u last=%x timeout=%u other=%u op=%x src=%x token=%x size=%u\n",
        b.sent,b.returned,b.issued,b.received,r.delivered,b.bad,b.last,r.misses,r.other,
        r.rejectedOp,r.rejectedSrc,r.rejectedToken,r.rejectedSize);
    if(r.other)printf("[TB321FU-AUDIO-REJECT] route=%x dst=%x header=%u for=%x status=%x\n",
                      r.route,r.target,r.header,r.answer,r.error);
    printf("[TB321FU-AUDIO-COMPARE] sizes=%u/%u/%u/%u bytes=%u nonzero=%u diff=%u guard=%u changed=%u\n",
        b.sizes[0],b.sizes[1],b.sizes[2],b.sizes[3],c.bytes,c.nonzero,c.unequal,c.guard,c.changed);
    if(r.streaming) {
        const auto &s=r.streamReport;
        printf("[TB321FU-PCM-STREAM] batches=%u blocks=%u chunks=%u frames=%u bytes=%u mute=%u diff=%u guard=%u changed=%u us=%u max_us=%u\n",
               s.batches,s.blocks,s.calls,s.frames,s.bytes,s.muted,s.diff,s.guard,s.changed,s.us,s.maxUs);
        const auto &x=s.excerpt;
        printf("[TB321FU-PCM-REF] batch=%u first=%u frames=%u repeats=%u hash=%u diff=%u max=%u\n",
               unsigned(TB_AUDIO_REF_BATCH),unsigned(TB_AUDIO_REF_FIRST),x.words/2,
               s.batches>TB_AUDIO_REF_BATCH?tb_audio::q23::framesPerBatch/TB_AUDIO_REF_FRAMES:0,
               x.hash,x.diff,x.max_delta);
    }
}

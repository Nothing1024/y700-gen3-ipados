// SPDX-License-Identifier: BSD-2-Clause-Patent
// Memory-only replay. Both real callers and the final mode publication run in this fixture.
#include <atomic>
#include <condition_variable>
#include <mutex>
#include <thread>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include "PadRpmhVote.h"
#include "Tb321fuDpuRefresh.h"

#undef assert
#define assert(expr) do { if (!(expr)) { \
    std::fprintf(stderr,"line %d: %s\n",__LINE__,#expr); std::_Exit(1); \
  } } while(0)

struct Lock { std::mutex mutex; };
static Lock lock, *gStandbyLock=&lock;
static thread_local bool held;
static std::atomic<bool> waitForLock;
static std::mutex barrier;
static std::condition_variable arrival;
static bool arrived;
static std::thread other;
static void IOLockLock(Lock *l) {
  assert(l==&lock && !held);
  if (waitForLock.exchange(false)) {
    std::lock_guard<std::mutex> guard(barrier);
    arrived=true;
    arrival.notify_one();
  }
  l->mutex.lock();
  held=true;
}
static void IOLockUnlock(Lock *l) {
  assert(l==&lock && held);
  held=false;
  l->mutex.unlock();
}
static unsigned gDdrFloorRequested, gDdrWakeRetry, gHoldsMmcx;
static unsigned gReady=1, gInStandby, gStandbyCount, gDdrFloorOk;
static unsigned gActivePanelHz, gActiveDdrKbps, gAwakeMmKbps, gCurOpp;
static unsigned off, gpu;
static unsigned *panel=&off, *pub=&gpu;
#define native_legacy_panel_off (*panel)
#define nt01_gpu_published (*pub)
#define IOLog(...) ((void)0)
static unsigned gDdrEnable=1, downDdr;
static void PE_parse_boot_argn(const char *name, unsigned *value, unsigned size){
  assert(size==sizeof(unsigned) && (!strcmp(name,"tb-dpu-standby") || !strcmp(name,"gpu-power")));
  *value=1;
}
static Opd2404RpmhInfo resource(unsigned id,unsigned width,unsigned vcd){
  Opd2404RpmhInfo r{};
  r.address=id; r.unit=2000000; r.width=width; r.vcd=vcd;
  return r;
}
static auto gMc0=resource(1,8,0), gSh0=resource(2,16,1), gSh1=resource(3,16,1),
            gAcv=resource(4,1,12), gMm0=resource(5,64,4),gMm1=resource(6,64,4),
            gMmcx=resource(7,1,0), gMx=resource(8,1,0);
extern "C" bool opd2404_rpmh_lookup(const char *name, Opd2404RpmhInfo *out){
  assert(!strcmp(name,"MC0") || !strcmp(name,"SH0") || !strcmp(name,"ACV"));
  *out= !strcmp(name,"MC0") ? gMc0 : (!strcmp(name,"SH0") ? gSh0 : gAcv);
  return true;
}
static unsigned mm;
static bool voteDpuRpmh(const Opd2404RpmhInfo &,const Opd2404RpmhInfo &,
    const Opd2404RpmhInfo &,const Opd2404RpmhInfo &,unsigned opp,unsigned kbps){
  assert(held && opp==gCurOpp);
  mm=kbps;
  return true;
}
enum Dir { Unset, Awake, Standby };
static Dir apps, disp;
struct Words { unsigned mc, sh, acv, count; };
static Words appWords,dispWords;
static bool eq(Words a,Words b){
  return a.mc==b.mc && a.sh==b.sh && a.acv==b.acv && a.count==b.count;
}
static char trace[80];
static unsigned used;
enum Phase { NoHook, BeforeApps, BeforeDisp };
static Phase hook;
static bool rejectOne, rejectMirror, sleepOther;
static unsigned cachedAttempts, mergedAfterFail;
static std::atomic<bool> cachedPending;
static void interleave();
static std::mutex traceLock;
static void add(char c){ std::lock_guard<std::mutex> guard(traceLock); assert(used+1<sizeof(trace)); trace[used++]=c; trace[used]=0; }
static unsigned word(unsigned a,unsigned p){ return 0x60000000u|(a<<14)|p; }
static Dir decode(const uint32_t *a,const uint32_t *v,unsigned n){
  const unsigned hz=gActivePanelHz;
  const bool high=hz>=144;
  assert(n==3u+high && a[0]==1 && a[n-2]==2 && a[n-1]==4);
  if(high) assert(a[1]==3 && v[1]==0x20000001u);
  assert(hz==120u || hz==144u || hz==165u);
  const bool sleep=v[0]==word(2800,5200);
  const unsigned ab=sleep ? 2800 : (hz==165 ? 9000 : (hz==144 ? 7500 : 2750));
  const unsigned ib=sleep ? 5200 : (hz==165 ? 9000 : (hz==144 ? 7500 : 5500));
  assert(v[0]==word(ab,ib) && v[n-2]==word(ab/2,ib/2));
  assert(v[n-1]==(high && !sleep ? 0x60000008u : 0x40000000u));
  return sleep ? Standby : Awake;
}
extern "C" bool opd2404_rpmh_send(unsigned client,const uint32_t *a,const uint32_t *v,unsigned n){
  if(client==OPD2404_RPMH_CLIENT_CPU){
    assert(n==3 && a[0]==1 && a[1]==2 && a[2]==4 && !held);
    if (cachedPending) ++mergedAfterFail;
    add('C'); return true;
  }
  assert(client==OPD2404_RPMH_CLIENT_DPU);
  assert(!gStandbyLock || held);
  assert(gReady && gActivePanelHz && gHoldsMmcx);
  ++cachedAttempts;
  if(rejectOne){ cachedPending=true; rejectOne=false; assert(decode(a,v,n)==Awake); add('X'); return false; }
  cachedPending=false;
  if(hook==BeforeApps) interleave(); // before the first individual transport lock
  apps=decode(a,v,n); appWords={v[0],v[n-2],v[n-1],n}; add(apps==Standby ? 'S':'A');
  return true;
}
static bool voteDispRscBcm(const uint32_t *a,const uint32_t *v,unsigned n){
  assert(!gStandbyLock || held);
  if(rejectMirror){ rejectMirror=false; add('x'); return false; }
  if(hook==BeforeDisp) interleave(); // previous transport has already returned
  disp=decode(a,v,n); dispWords={v[0],v[n-2],v[n-1],n}; add(disp==Standby ? 's':'a');
  return true;
}

static bool modeOK;
static void tick(unsigned);
struct MmioWin { unsigned va; };
static MmioWin mapWin(uint64_t id,unsigned size){
  assert(id==tb_dpu_refresh::kVbifRtPhys && size==4096u);
  tick(9); // a governor decision during the pre-refresh initialization stage
  return {1};
}
static void unmapWin(MmioWin) {}
static void applyVbifRtForVig(unsigned,void*) {}
static bool applyPanelRefresh(unsigned hz,unsigned,unsigned){
  assert(hz==144 || hz==165);
  return modeOK;
}
// BOARD

// The contender starts while the first caller holds the real critical section.
// It signals before actually taking the lock. Never recurse into a fake lock.
static void interleave(){
  assert(held && !other.joinable());
  hook=NoHook;
  std::unique_lock<std::mutex> guard(barrier);
  arrived=false;
  waitForLock=true;
  other=std::thread([]{
    if (sleepOther) tb321fu_dpu_power_set_standby(true);
    else ensureDdrFloor();
  });
  arrival.wait(guard,[]{return arrived;});
}
static void blank(){ off=1; tb321fu_dpu_power_set_standby(true); }
static void wake(){ off=0; tb321fu_dpu_power_set_standby(false); }
static void reset(unsigned hz){
  assert(!held && !other.joinable());
  gActivePanelHz=hz;
  const auto mode=tb_dpu_refresh::oppForMode(hz,true,0);
  gActiveDdrKbps=mode.ddrKbps; gAwakeMmKbps=mode.mmKbps; gCurOpp=mode.oppIdx;
  gInStandby=gStandbyCount=gDdrFloorOk=gDdrFloorRequested=gDdrWakeRetry=off=used=downDdr=mm=0;
  gReady=gHoldsMmcx=gpu=1; gStandbyLock=&lock;
  cachedAttempts=mergedAfterFail=0; cachedPending=false; rejectMirror=rejectOne=false;
  trace[0]=0; apps=disp=Unset; hook=NoHook;
  gDdr={}; initCpuDdr();
  assert(gDdr.ready && !gDdr.curLevel && gDdr.count==3);
}
static void releaseCpu() {
  for(unsigned i=0;i<8;i++) tick(0);
  assert(!gDdr.curLevel && !held && !gDdr.votesFail);
}
static void restored() {
  assert(gDdrFloorOk && !gDdrWakeRetry && !gInStandby && !held && apps==Awake && disp==Awake);
  assert(eq(appWords,dispWords));
}
static Words initCase(unsigned request,bool success,bool early){
  reset(request);
  modeOK=success;
  gActivePanelHz=gReady=gHoldsMmcx=0;
  gpu=early;
  finishInit(request);
  const unsigned finalHz=success ? request : 120u;
  assert(gActivePanelHz==finalHz && gReady && gHoldsMmcx);
  assert(gDdrFloorOk==unsigned(early) && used==(early?3:0));
  gpu=1;
  tick(9); ensureDdrFloor();
  assert(!strcmp(trace,early?"CAa":"AaC") && cachedAttempts==1);
  restored();
  return appWords;
}
static void transitions(unsigned hz){
  reset(hz); tick(9); ensureDdrFloor(); blank();
  assert(gInStandby && !strcmp(trace,"AaCSs") && apps==Standby && disp==Standby);
  blank(); releaseCpu(); ensureDdrFloor(); assert(!strcmp(trace,"AaCSsC"));
  wake(); restored(); assert(mm==gAwakeMmKbps);
  reset(hz); ensureDdrFloor(); blank(); tick(9);
  assert(!strcmp(trace,"AaSsC")); wake(); restored();
  for(bool published:{true,false}){
    reset(hz); gpu=published;
    tick(published?0:9); assert(!used);
    blank(); assert(gInStandby && !used && !gDdrFloorOk);
    gpu=1; tick(9); blank(); releaseCpu(); ensureDdrFloor();
    assert(!strcmp(trace,"CC") && !cachedAttempts && !gDdrFloorOk);
    wake(); assert(!strcmp(trace,"CCAa")); restored();
    ensureDdrFloor(); assert(cachedAttempts==1);
  }
  reset(hz); blank(); wake(); assert(!used && !gDdrFloorOk);
  reset(hz); gStandbyLock=nullptr; ensureDdrFloor(); tick(9); blank();
  assert(!strcmp(trace,"AaC")); restored();
  reset(hz); gMc0.address=0; ensureDdrFloor(); assert(!used); gMc0.address=1;
  gSh0.address=0; ensureDdrFloor(); assert(!used); gSh0.address=2;
  ensureDdrFloor(); restored();
  reset(hz); tb321fu_dpu_power_set_standby(true);
  assert(!gInStandby && !used); tick(9); restored();
}
static void lateWake(unsigned hz){
  reset(hz); blank(); tick(9); rejectOne=true; wake();
  assert(!gDdrFloorOk && gDdrWakeRetry && !strcmp(trace,"CX"));
  blank(); releaseCpu();
  assert(!strcmp(trace,"CXSsC") && !mergedAfterFail && !gDdrFloorOk);
  wake(); restored(); assert(!strcmp(trace,"CXSsCAa"));
}
static void retryBudget(unsigned hz){
  reset(hz); ensureDdrFloor(); blank(); rejectOne=true; wake();
  // A persistent timeout after previous success must not poll on every frame.
  for(int i=0;i<4;i++){ rejectOne=true; ensureDdrFloor(); }
  rejectOne=false;
  assert(!strcmp(trace,"AaSsXX") && gDdrFloorOk && !gDdrWakeRetry);
  blank(); tick(9); releaseCpu(); assert(!mergedAfterFail && apps==Standby && disp==Standby);
  assert(!strcmp(trace,"AaSsXXSsCC"));
  wake(); restored();
}
static void failures(unsigned hz){
  reset(hz); rejectOne=true; tick(9);
  // The model deliberately retains the attempted value in a separate cache on failure.
  assert(!gDdrFloorOk && !strcmp(trace,"XC") && mergedAfterFail==1);
  blank(); releaseCpu(); assert(!strcmp(trace,"XCC") && mergedAfterFail==2);
  wake(); restored(); assert(!strcmp(trace,"XCCAa"));
  reset(hz); blank(); tick(9); rejectOne=true; wake();
  assert(!gDdrFloorOk && gDdrWakeRetry && !gInStandby && !strcmp(trace,"CX"));
  ensureDdrFloor(); restored();
  reset(hz); ensureDdrFloor(); blank(); rejectOne=true; wake();
  assert(gDdrFloorOk && gDdrWakeRetry && !gInStandby && !strcmp(trace,"AaSsX"));
  tick(9); restored(); assert(!strcmp(trace,"AaSsXAaC"));
  reset(hz); tick(9); blank(); rejectOne=true; wake();
  // No successful frame or retry between this failed wake and a new sleep.
  blank(); releaseCpu();
  assert(!strcmp(trace,"AaCSsXSsC") && !mergedAfterFail);
  wake(); restored();
  reset(hz); ensureDdrFloor(); blank(); rejectMirror=true; wake();
  assert(gDdrFloorOk && !strcmp(trace,"AaSsAx") && disp==Standby);
  ensureDdrFloor(); assert(!strcmp(trace,"AaSsAx"));
  blank(); wake(); restored();
  reset(hz); rejectMirror=true; ensureDdrFloor(); ensureDdrFloor();
  assert(gDdrFloorOk && !strcmp(trace,"Ax") && disp==Unset);
  blank(); wake(); restored();
}
static void contend(unsigned hz){
  for(Phase which:{BeforeApps,BeforeDisp}) for(bool sleep:{true,false}){
    reset(hz); off=sleep; hook=which; sleepOther=sleep;
    tick(9);
    assert(other.joinable()); other.join();
    assert(gInStandby==unsigned(sleep) && gDdrFloorOk && !held);
    assert(cachedAttempts==(sleep?2u:1u));
    if(sleep){
      assert(apps==Standby && disp==Standby && gStandbyCount==1);
      assert(!strcmp(trace,"AaCSs") || !strcmp(trace,"AaSsC"));
      wake();
    }else assert(!strcmp(trace,"AaC"));
    restored();
  }
}
int main(int argc,char **argv){
  assert(argc==2);
  for(unsigned hz:{120u,144u,165u}){
    if(!strcmp(argv[1],"init")){
      assert(eq(initCase(hz,true,true),initCase(hz,true,false)));
      if(hz!=120) assert(eq(initCase(hz,false,true),initCase(hz,false,false)));
    }else if(!strcmp(argv[1],"directions")) transitions(hz);
    else if(!strcmp(argv[1],"failures")) failures(hz);
    else if(!strcmp(argv[1],"lateWake")) lateWake(hz);
    else if(!strcmp(argv[1],"retryBudget")) retryBudget(hz);
    else if(!strcmp(argv[1],"concurrent")) contend(hz);
    else assert(false);
  }
}

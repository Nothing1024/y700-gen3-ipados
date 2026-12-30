# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Apply 24A446 Apple80211 and ifnet handling to staged Sheng WifiNet.cpp."""


def patch_ifstats(src):
    # Keep both progress baselines and the current stall across missing samples.
    # The traffic logger has the same read, so match the comparison as well.
    compare = '  const bool moving = stats.packets_in != lastIn, offered = gRxFrames != lastFrames;'
    old = '  struct ifnet_stats_param stats; memset(&stats, 0, sizeof stats); ifnet_stat(gIf, &stats);\n' + compare
    if src.count(old) != 1:
        raise ValueError('WifiNet.cpp expected one check_input statistics read')
    return src.replace(old, '  struct ifnet_stats_param stats{};\n  if (ifnet_stat(gIf, &stats)) return;\n' + compare)


def patch_devmtu(src):
    # The raw en0 driver sets one MTU at attach and has no resizing path.
    # Revisit the advertised limits if either of those assumptions changes.
    media = '  case SIOCGIFMEDIA: {'
    fixed = 'case SIOCSIFMTU: case SIOCADDMULTI: case SIOCDELMULTI: case SIOCSIFADDR: case SIOCSIFMEDIA: return 0;'
    if (src.count(media) != 1 or 'case SIOCGIFDEVMTU:' in src or
            src.count('ifnet_set_mtu(') != 1 or 'ifnet_set_mtu(ifp, 1500);' not in src or
            src.count('case SIOCSIFMTU:') != 1 or fixed not in src):
        raise ValueError('WifiNet.cpp expected a fixed 1500-byte MTU and one media handler')
    return src.replace(media, '''  case SIOCGIFDEVMTU: {
    // DLIL can pass a zeroed ifreq during attach, before gIf is published.
    if (!ifp || ifp == kKernelRequest || !data) return EINVAL;
    static_assert(ETHERMTU == 1500 && sizeof(struct ifdevmtu) == 12 &&
                  __builtin_offsetof(struct ifreq, ifr_devmtu) == 16, "24A446 ifdevmtu layout");
    const int mtu = static_cast<int>(ifnet_mtu(ifp));
    if (mtu != ETHERMTU) return EOPNOTSUPP;
    static_cast<struct ifreq *>(data)->ifr_devmtu = {mtu, mtu, mtu};
    return 0;
  }
''' + media)


def patch_scan(src):
    src = patch_ifstats(src)
    src = patch_devmtu(src)

    def replace(old, new):
        nonlocal src
        if src.count(old) != 1:
            raise ValueError(f'WifiNet.cpp expected exactly one anchor {old[:80]!r}')
        src = src.replace(old, new, 1)

    replace('#include "WifiScan.h"', '#include <pexpert/pexpert.h>\n#include "WifiScan.h"')
    replace('#include "WifiScanPolicy.h"',
            '#include "WifiScanPolicy.h"\n#include "Tb321fuWifiScan27.h"')
    replace('unsigned gScanCursor, gScanning;', 'unsigned gScanning;')
    replace('unsigned gResultsShown;\n', '')
    # nw_wifi_connect can report radio-down after the earlier gPower checks.
    # Convert only the pinned Ath12k shim's -ENETDOWN (shim/libc/errno.h).
    replace('      return r ? EINVAL : 0; }',
            '      return r == -100 ? ENETDOWN : (r ? EINVAL : 0); }')
    # Control ioctls, the station worker and timer callbacks can overlap.
    # Use the same atomic storage for every load and store of both flags.
    replace('bool gPower = true;\nbool gLinkSuppressed;',
            '_Atomic(bool) gPower = true;\n_Atomic(bool) gLinkSuppressed;')
    # Ath12k clears the frequency on entering NW_STA_AUTH. Until it reports
    # one, fill_channel(0) would wrap the unsigned subtraction to channel 858992977.
    replace('case kChannel: if (st.state < NW_STA_AUTH) return ENOENT;',
            'case kChannel: if (st.state < NW_STA_AUTH || !st.freq_mhz) return ENOENT;')
    # The second SIOCGIFMEDIA call supplies space for the advertised media
    # list. XNU's compat_ifmu_ulist reads that list after the driver returns.
    replace('struct ifmediareq *m = static_cast<struct ifmediareq *>(data);',
            '''struct ifmediareq *m = static_cast<struct ifmediareq *>(data);
    static_assert(sizeof(*m) == 44 && __builtin_offsetof(struct ifmediareq, ifm_ulist) == 36 &&
                  sizeof(m->ifm_current) == 4, "24A446 64-bit ifmediareq layout");
    const int capacity = m->ifm_count;''')
    replace('m->ifm_active = IFM_IEEE80211 | IFM_AUTO; m->ifm_count = 1;\n    return 0;',
            '''m->ifm_active = IFM_IEEE80211 | IFM_AUTO; m->ifm_count = 1;
    if (ifp && ifp != kKernelRequest && capacity > 0 && m->ifm_ulist)
      return copyout(&m->ifm_current, reinterpret_cast<user_addr_t>(m->ifm_ulist), sizeof m->ifm_current);
    return 0;''')
    replace('gRxProfile = diagnostics != 0; }',
            '''gRxProfile = diagnostics != 0; }
  { uint32_t mode = 0; tbwifi::rssiEnabled = PE_parse_boot_argn("tb-rssi", &mode, sizeof mode) && mode == 1; }
  { const char *args = PE_boot_args();
    tbwifi::paceHits = tbwifi::optIn(args, "tb-g2", '2') && tbwifi::optIn(args, "tb-wc", '1'); }''')
    # SET_PORT can arrive under Ath12k's RTNL and wiphy locks. Dispatch the
    # DLIL callbacks outside that stack, independently of the scan timer.
    replace('void post_link(bool up) {', '''#if !SHENG_WIFI_ETHERNET
enum : unsigned { kTbLinkDown = 1, kTbLinkUp = 2 };
static thread_call_t gTbLinkCall;
static unsigned gTbLinkPending;

static void tb_link_delivery(thread_call_param_t, thread_call_param_t) {
  const unsigned pending = __atomic_exchange_n(&gTbLinkPending, 0u, __ATOMIC_ACQ_REL);
  if (!pending) return;
  // No interface pointer is kept by the work item. Pin the current en0
  // through dispatch, and ignore a replacement with the same name.
  ifnet_t iface = nullptr;
  const int error = ifnet_find_by_name("en0", &iface);
  if (!iface) return;
  if (!error && iface == __atomic_load_n(&gIf, __ATOMIC_ACQUIRE)) {
    const unsigned state = (ifnet_flags(iface) & IFF_RUNNING) ? kTbLinkUp : kTbLinkDown;
    // Emit the current state once per batch. If a concurrent transition
    // made this batch stale, ONCE will run the next one. Never suppress a
    // new batch just because its final state matches a prior association.
    if (pending & state) {
      struct net_event_data data{};
      data.if_family = IFNET_FAMILY_ETHERNET;
      memcpy(data.if_name, "en", 3);
      alignas(struct kern_event_msg) uint8_t bytes[KEV_MSG_HEADER_SIZE + sizeof data]{};
      auto *event = reinterpret_cast<struct kern_event_msg *>(bytes);
      event->total_size = sizeof bytes;
      event->vendor_code = KEV_VENDOR_APPLE;
      event->kev_class = KEV_NETWORK_CLASS;
      event->kev_subclass = KEV_DL_SUBCLASS;
      event->event_code = state == kTbLinkUp ? KEV_DL_LINK_ON : KEV_DL_LINK_OFF;
      memcpy(bytes + KEV_MSG_HEADER_SIZE, &data, sizeof data);
      // DLIL already posts the socket event after updating protocol and
      // NECP clients. A failed post must not repeat those callbacks.
      (void)ifnet_event(iface, event);
    }
  }
  ifnet_release(iface);
}
#endif

// The worker can have copied UP while an explicit disconnect is posting DOWN.
// The serial still rejects that snapshot after suppression has cleared.
static unsigned gTbDownSerial;
static bool tb_link_current(unsigned serial) {
  return __atomic_load_n(&gTbDownSerial, __ATOMIC_ACQUIRE) == serial && gPower && !gLinkSuppressed;
}
void post_link(bool up, unsigned serial = __atomic_load_n(&gTbDownSerial, __ATOMIC_ACQUIRE)) {
  if (up && !tb_link_current(serial)) return;
  if (!up) tbwifi::invalidateBeacons(continuous_ms());
  tbwifi::resetHits();''')
    replace('''  if (!gIf) return;
  ifnet_set_flags(gIf, up ? IFF_RUNNING : 0, IFF_RUNNING);''',
            '''  ifnet_t iface = __atomic_load_n(&gIf, __ATOMIC_ACQUIRE);
  if (!iface || ifnet_set_flags(iface, up ? IFF_RUNNING : 0, IFF_RUNNING)) return;
  // A disconnect can finish during ifnet_set_flags. Repair before waking
  // DLIL. Only the station worker can publish another UP.
  if (up && !tb_link_current(serial)) {
    gLinkUpMs = 0;
    if (!(ifnet_flags(iface) & IFF_RUNNING) || ifnet_set_flags(iface, 0, IFF_RUNNING)) return;
    if (!gTbLinkCall) return;
    up = false;
  }
  const unsigned state = up ? kTbLinkUp : kTbLinkDown;
  if (gTbLinkCall) {
    __atomic_fetch_or(&gTbLinkPending, state, __ATOMIC_RELEASE);
    // Always enter, even if already running. ONCE requeues at callback exit.
    thread_call_enter(gTbLinkCall);
    return;
  }
  // Allocation failure only: retain the original event socket path.''')
    replace('void post_link_down(bool involuntary, int reason) {',
            '''void post_link_down(bool involuntary, int reason) {
  __atomic_add_fetch(&gTbDownSerial, 1u, __ATOMIC_RELEASE);''')
    replace('void on_connect_done(int result) {',
            '''void on_connect_done(int result) {
  const unsigned serial = __atomic_load_n(&gTbDownSerial, __ATOMIC_ACQUIRE);''')
    replace('  if (result == NW_RES_OK && snapshot.state != NW_STA_UP) {',
            '''  if (!tb_link_current(serial)) return;
  if (result == NW_RES_OK && snapshot.state != NW_STA_UP) {''')
    replace('''  post_link(result == NW_RES_OK);
  if (pending) post_association_result();
  if (result == NW_RES_OK) {''',
            '''  post_link(result == NW_RES_OK, serial);
  if (pending) post_association_result();
  if (result == NW_RES_OK && tb_link_current(serial)) {''')
    replace('''    post_event(kEvSsidChanged, nullptr, 0); post_event(kEvBssidChanged, &bev, sizeof bev);
    nw_wifi_status st; nw_wifi_status_get(&st);''',
            '''    post_event(kEvSsidChanged, nullptr, 0);
    if (!tb_link_current(serial)) return;
    post_event(kEvBssidChanged, &bev, sizeof bev);
    nw_wifi_status st; nw_wifi_status_get(&st);
    if (!tb_link_current(serial) || st.state != NW_STA_UP) return;''')
    replace('  gIf = ifp; ifnet_set_flags(ifp, IFF_UP, IFF_UP);',
            '''  // The board publishes one permanent ifnet after successful attach.
  gTbLinkCall = thread_call_allocate_with_options(tb_link_delivery, nullptr,
                         THREAD_CALL_PRIORITY_KERNEL, THREAD_CALL_OPTIONS_ONCE);
  __atomic_store_n(&gIf, ifp, __ATOMIC_RELEASE);
  ifnet_set_flags(ifp, IFF_UP, IFF_UP);''')
    # Poll once after the last sleep too. A power-off cancels this join,
    # even if the wireless worker is still applying the radio transition.
    replace('  for (unsigned waited = 0; waited < 2000; waited += 10) {',
            '  for (unsigned waited = 0; waited <= 2000; waited += 10) {\n'
            '    if (!gPower) return ENETDOWN;')
    replace('    IOSleep(10);\n  }\n  log(4, "wifi-net: disconnect did not drain',
            '    if (waited < 2000) IOSleep(10);\n  }\n  log(4, "wifi-net: disconnect did not drain')
    replace('gPower = next; log(6,', 'gPower = next; if (!next) tbwifi::invalidateBeacons(continuous_ms()); log(6,')
    replace('case kScanCacheClear: memset(&gAir, 0, sizeof gAir);',
            'case kScanCacheClear: tbwifi::invalidateBeacons(continuous_ms()); tbwifi::resetHits(); memset(&gAir, 0, sizeof gAir);')
    replace('const int error = sheng_kev_post(&msg);',
            'const int error = sheng_kev_post(&msg);\n'
            '  if (code == kEvScanDone) {\n'
            '    if (error) tbwifi::resetHits();\n'
            '    tbwifi::note(error ? tbwifi::DoneErrors : tbwifi::Done);\n  }')
    replace('    int e = apple80211(cmd == SIOCSA80211, *rq);', '''    int e = apple80211(cmd == SIOCSA80211, *rq);
    if (cmd != SIOCSA80211 && rq->req_type == tbwifi::kBeaconScanCache)
      tbwifi::beaconRequest(e, !rq->req_kernel);
    if (cmd == SIOCSA80211 && (rq->req_type == kScanReq || rq->req_type == kScanReqMultiple)) {
      tbwifi::request(rq->req_type, e);
    }''')
    replace('void on_scan_done() { __atomic_store_n(&gScanning, 0u, __ATOMIC_RELEASE); gScanCursor = 0; post_event(kEvScanDone, nullptr, 0); }',
            '''void on_scan_done() {
  tbwifi::finish(continuous_ms());
  tbwifi::resetHits();
  tbwifi::rewind();
  tbwifi::beaconSnapshot();
  __atomic_store_n(&gScanning, 0u, __ATOMIC_RELEASE);
  post_event(kEvScanDone, nullptr, 0);
}''')
    replace('void cached_scan_done(thread_call_param_t, thread_call_param_t) { on_scan_done(); }',
            '''void cached_scan_done(thread_call_param_t, thread_call_param_t owner) {
  // XNU snapshots param1 at dequeue. A callback already running when the
  // timer is rearmed must not satisfy the new SET before it returns.
  unsigned cached = static_cast<unsigned>(reinterpret_cast<uintptr_t>(owner));
  if (!(cached & tbwifi::Cached)) return;
  if (!__atomic_compare_exchange_n(&gScanning, &cached, 0u, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;
  post_event(kEvScanDone, nullptr, 0);
}''')
    replace('memcpy(&scanType, out.raw + 0x34, 4);',
            '''memcpy(&scanType, out.raw + 0x34, 4);
        if (!rq.req_kernel && sheng_wifi_scan_u32(out.raw) == 1)
          tbwifi::observeScan10(scanType, rq.req_len, rq.req_data);''')
    # Apple80211Scan may read the rows immediately. 24A446 Apple80211ScanAsync
    # also expects a completion after SET, even on a type-3 cache hit. Reset
    # the iterator here, never midway through a synchronous reader's walk.
    replace('if (scanType == kScanTypeCached && nw_wifi_bss_count() > 0) { gScanCursor = 0; gResultsShown = 24; return 0; }',
            '''const uint64_t hitTicket = scanType == kScanTypeCached ? tbwifi::hitTicket() : 0;
      const bool heldRows = scanType == kScanTypeCached ? tbwifi::hasFreshBss() : nw_wifi_bss_count() > 0;
      const bool cacheHit = scanType == kScanTypeCached && heldRows;
      if (cacheHit) tbwifi::rewind();''')
    replace('const bool psThrottle = link == ShengWifiLinkUp && nw_wifi_bss_count() > 0 &&',
            'const bool psThrottle = link == ShengWifiLinkUp && heldRows &&')
    replace('if (psThrottle || !sheng_wifi_scan_on_air(&gAir, link, now - gLinkUpMs, nw_wifi_bss_count() > 0,',
            'if (cacheHit || psThrottle || !sheng_wifi_scan_on_air(&gAir, link, now - gLinkUpMs, heldRows,')
    replace('(now - gLastPsScanMs) < 60000u;',
            '(now - gLastPsScanMs) < 60000u &&\n'
            '                              tbwifi::covered(gAir, mhz, frequencies, now);')
    # thread_call_enter1_delayed replaces the deadline if already pending. Do not
    # postpone completion indefinitely on repeated queries for the same data.
    replace('        if (!gCachedScan) gCachedScan = thread_call_allocate(cached_scan_done, nullptr);',
            '''        // Keep the low two state bits. Only the owner can retire this timer.
        static unsigned nextCached = tbwifi::Cached;
        const unsigned cached = __atomic_fetch_add(&nextCached, 4u, __ATOMIC_RELAXED);
        unsigned idle = 0;
        if (!__atomic_compare_exchange_n(&gScanning, &idle, cached, false,
                                         __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return 0;
        thread_call_t timer = __atomic_load_n(&gCachedScan, __ATOMIC_ACQUIRE);
        if (!timer) {
          thread_call_t fresh = thread_call_allocate(cached_scan_done, nullptr);
          if (fresh) {
            if (__atomic_compare_exchange_n(&gCachedScan, &timer, fresh, false,
                                            __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) timer = fresh;
            else thread_call_free(fresh);
          }
        }
        if (!timer) {
          unsigned failed = cached;
          __atomic_compare_exchange_n(&gScanning, &failed, 0u, false, __ATOMIC_RELEASE, __ATOMIC_RELAXED);
          return ENOMEM;
        }''')
    replace('gScanning = 1; gScanCursor = 0; gResultsShown = 24; uint64_t at; clock_interval_to_deadline(2000,',
            '''if (!cacheHit) tbwifi::rewind();
        uint64_t at; clock_interval_to_deadline(cacheHit ? tbwifi::hitDelay(hitTicket, now) : 2000,''')
    replace('thread_call_enter_delayed(gCachedScan, at);', '''
        // Only serialize enqueue. A preempted submitter must not replace a
        // newer deadline. Neither callback nor radio path takes this lock.
        lck_mtx_lock(gLock);
        if (__atomic_load_n(&gScanning, __ATOMIC_ACQUIRE) == cached)
          thread_call_enter1_delayed(timer, reinterpret_cast<thread_call_param_t>(cached), at);
        lck_mtx_unlock(gLock);''')
    replace('''      const bool merged = __atomic_load_n(&gScanning, __ATOMIC_ACQUIRE) != 0;
      gScanning = 1; gScanCursor = 0; gResultsShown = link == ShengWifiLinkNone ? 0 : 24;''',
            '''      const unsigned previous = __atomic_exchange_n(&gScanning, tbwifi::InFlight, __ATOMIC_ACQ_REL);
      const bool merged = previous == tbwifi::InFlight;
      if (!merged) __atomic_store_n(&tbwifi::startedMs, now, __ATOMIC_RELEASE);''')
    replace('if (result) { __atomic_store_n(&gScanning, 0u, __ATOMIC_RELEASE); return ENETDOWN; }',
            '''if (result) {
        if (!merged) {
          __atomic_store_n(&tbwifi::startedMs, 0, __ATOMIC_RELEASE);
          unsigned active = tbwifi::InFlight;
          if (__atomic_compare_exchange_n(&gScanning, &active, previous, false,
                                          __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE) && (previous & tbwifi::Cached))
            cached_scan_done(nullptr, reinterpret_cast<thread_call_param_t>(previous));
        }
        return ENETDOWN;
      }
      if (!frequencies) tbwifi::note(tbwifi::AllBand);''')
    replace('sheng_wifi_scan_result_stamp(&r, b.ie, b.ie_len,',
            'sheng_wifi_scan_result_stamp(&r, b.ie, tbwifi::elements(b, requestBytes),')
    # Keep the BSS snapshot in unused space in the per-ioctl allocation.
    replace('channels_list chans; scan_result res; };',
            'channels_list chans; scan_result res; struct { scan_result item; nw_bss_info bss; } row; };')
    start, stop = src.index('  case kScanResult: {'), src.index('  case kCurrentNetwork: {')
    block = src[start:stop]
    if 'gScanCursor++;' not in block or 'return copy_out(rq, &out.res, sizeof out.res);' not in block:
        raise ValueError('WifiNet.cpp scan iterator changed')
    replace(block, '''  case tbwifi::kRssiBounds: {
    if (!tbwifi::rssiEnabled) return EOPNOTSUPP;
    // 24A446 IO80211 uses four int32s. Follow qvanise's station policy
    // for the signed dBm bounds and threshold, never report signal as +dBm.
    const int32_t bounds[4] = { 1, -100, 0, -80 };
    if (rq.req_len != sizeof bounds) return EINVAL;
    return copy_out(rq, bounds, sizeof bounds);
  }
  case tbwifi::kBeaconScanCache: {
    // IO80211 in 24A446 requests one full scan_result per GET. Never start
    // a scan, arm a timer or deliver an event on this read-only path.
    if (rq.req_len != sizeof(scan_result) || !rq.req_data) return EINVAL;
    if (!gPower || st.state == NW_STA_OFF) return ENETDOWN;
    if (gLinkSuppressed || nw_wifi_teardown_pending()) return EBUSY;
    uint64_t ticket;
    int error = tbwifi::nextBeacon(out.row.bss, continuous_ms(), ticket);
    if (error) return error;
    fill_result(out.row.item, out.row.bss, rq.req_len);
    if (!tbwifi::beaconCurrent(ticket)) return EIO;
    if (!gPower) error = ENETDOWN;
    else if (gLinkSuppressed || nw_wifi_teardown_pending()) error = EBUSY;
    else error = copy_out(rq, &out.row.item, sizeof out.row.item);
    if (error) tbwifi::rollBack(ticket, false, tbwifi::beaconCursor);
    return error;
  }
  case kScanResult: {
    tbwifi::note(tbwifi::Gets);
    tbwifi::set(tbwifi::LastBytes, rq.req_len);
    uint64_t ticket = __atomic_load_n(&tbwifi::cursor, __ATOMIC_ACQUIRE);
    const int count = nw_wifi_bss_count();
    while (tbwifi::reserveRow(tbwifi::cursor, ticket, count)) {
      nw_bss_info &b = out.row.bss;
      if (nw_wifi_bss_get(static_cast<uint16_t>(ticket), &b)) {
        tbwifi::rollBack(ticket, true);
        break;
      }
      if (sheng_wifi_held_stale(b.age_ms)) { tbwifi::note(tbwifi::Stale); ++ticket; continue; }
      fill_result(out.row.item, b, rq.req_len);
      if (!tbwifi::currentRow(tbwifi::cursor, ticket)) break;
      const int error = copy_out(rq, &out.row.item, sizeof out.row.item);
      if (error) {
        tbwifi::rollBack(ticket, false);
        tbwifi::note(tbwifi::Failed);
      } else if (!rq.req_kernel) {
        tbwifi::delivered(rq.req_len, out.row.item);
      }
      return error;
    }
    tbwifi::note(tbwifi::End);
    return EIO;
  }
''')
    return src

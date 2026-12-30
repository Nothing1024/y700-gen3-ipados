#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build TB321FU iPadOS 27.0.1 (24A446) arm64e board archives.

Produces:
  1) build/native-legacy-display/libNativeLegacyDisplay.late.a
     NativeLegacyDisplay + NativeGOPPresenter + TB321FU probe + AppleKeyStoreState
     (NativeKeyStoreEvents), bound against legacy-display-24A446.json (379-slot vtable,
     base_slots=168, instance_size=0x1dd8, iOS ABI).
  2) build/tb321fu-stage3b/libTb321fuStage3B.a
     TB321FU Gate-1 Gunyah watchdog/autoreset service, diag sysctl, Novatek SPI touch +
     buttons, KTZ8866 backlight, NativeHidInput (hid-device-24A446.json, 207 slots),
     USB XDCI (usb-xdci-24A446.json, 280 slots), RPMh/Thermal/CpuFreq/DpuPower/RTC/
     PowerIdle/DualC/DP/PCC/CamProbe, QcomIris VPU 3.3, Ath12kWifi (SHENG_WIFI_ETHERNET=0),
     QcaBluetooth (UART.SK H4), ADSP/FastRPC/Sensors/Audio (2xAW88461)/Battery.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'kits/XnuPrelink'))
from kernel_target import ARCH, IOS_VERSION, TRIPLE, check_object  # noqa: E402

BUILD = os.environ.get('UNIXNU_IPSW_BUILD', '')
if (ARCH != 'arm64e' or IOS_VERSION.split('.')[0] != '27' or
        os.environ.get('UNIXNU_XNU_TARGET') == 'macosx' or BUILD != '24A446'):
    raise SystemExit(
        f'This TB321FU builder supports arm64e iPadOS 27.0.1 (24A446) only '
        f'(got arch={ARCH!r} ios={IOS_VERSION!r} target={os.environ.get("UNIXNU_XNU_TARGET")!r} build={BUILD!r})'
    )

OUT = ROOT / 'build/native-legacy-display'
STAGE = ROOT / 'build/tb321fu-stage3b'
HID_OUT = ROOT / 'build/tb321fu-hid'
for directory in (OUT, STAGE, HID_OUT):
    directory.mkdir(parents=True, exist_ok=True)
KITS = ROOT / 'kits/tb321fu'
DRIVERS = ROOT / 'drivers'
CLEAN_ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
CPP_RECORD = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
C_RECORD = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json'
BSD_RECORD = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/bsd/DEVELOPMENT/kern_exec.o.json'
KERNELCACHE_SHA = '38e6d9fa5f789b8228f4617ef4c6d2a3fd8ab564abdc9b62920f1db53fc1780a'

DEVICE = Path(os.environ.get('UNIXNU_DEVICE') or ROOT).resolve()
WORKSPACE = DEVICE.parent
SHENG_PACKAGE = WORKSPACE / 'refs/UniXNU-sheng/package'
CAIHONG_ROOT = WORKSPACE / 'refs/UniXNU-caihong'
ATH12K_ROOT = WORKSPACE / 'refs/Ath12kWifi'

# Auto-stage fresh-clone kernel .cache/ dependencies (QcomIris-work, QcaBluetooth-work, Ath12kWifi objects)
if not (
    (DEVICE / '.cache/QcomIris-work/kernel/VtParavirt.cpp').is_file()
    and (DEVICE / '.cache/QcaBluetooth-work/src/qbt_transport.c').is_file()
    and (DEVICE / '.cache/tb321fu-ath12k-build/objects').is_dir()
    and len(list((DEVICE / '.cache/tb321fu-ath12k-build/objects').glob('*.o'))) > 10
):
    prep_script = DEVICE / 'scripts/prepare-tb321fu-kernel-deps.py'
    if prep_script.is_file():
        subprocess.run([sys.executable, str(prep_script)], env=CLEAN_ENV, check=True)


def require(cond, message):
    if not cond:
        raise SystemExit(message)


def resolve_build_id():
    override = os.environ.get('TB321FU_BUILD_ID', '').strip()
    if override:
        return override
    try:
        sha12 = subprocess.check_output(
            ['git', '-C', str(DEVICE), 'rev-parse', '--short=12', 'HEAD'],
            text=True, stderr=subprocess.DEVNULL, env=CLEAN_ENV).strip()
        dirty = subprocess.run(
            ['git', '-C', str(DEVICE), 'diff', '--quiet', 'HEAD'],
            env=CLEAN_ENV).returncode != 0
        return f'{sha12}-dirty' if dirty else sha12
    except Exception:
        return 'unknown'


TB321FU_BUILD_ID = resolve_build_id()


def run_driver_object_audit(objects):
    dev_scripts = DEVICE / 'scripts'
    for candidate in (Path(__file__).resolve().parent, dev_scripts):
        if (candidate / 'driver_obj_audit.py').is_file():
            if str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
            break
    import driver_obj_audit as doa
    max_by, mmio_n, errs = doa.audit_objects(objects)
    if errs:
        joined = '\n'.join(f'  - {e}' for e in errs)
        raise SystemExit(f'FAIL: driver_obj_audit blocked archive ({len(errs)} errors):\n{joined}')
    peak_name, peak_bytes = max(max_by.items(), key=lambda kv: kv[1]) if max_by else ('none', 0)
    print(f'PASS: driver_obj_audit checked {len(objects)} objects '
          f'(mmio_helpers={mmio_n}, max_stack={peak_bytes}B in {peak_name}, errors=0)')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(cmd, **kw):
    kw.setdefault('env', CLEAN_ENV)
    return subprocess.check_output([str(x) for x in cmd], timeout=300, **kw)


def fixture(name):
    for cand in (ROOT / 'scripts' / f'{name}-{BUILD}.json', DEVICE / 'scripts' / f'{name}-{BUILD}.json'):
        if cand.is_file():
            data = json.loads(cand.read_text())
            require(data.get('kernelcache_sha256') == KERNELCACHE_SHA, f'{cand}: kernelcache digest differs')
            return cand, data
    raise SystemExit(f'missing fixture {name}-{BUILD}.json')


def sdk_path():
    try:
        value = subprocess.check_output(
            ['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], text=True,
            stderr=subprocess.DEVNULL, env=CLEAN_ENV).strip()
        if value and Path(value).is_dir():
            return value
    except Exception:
        pass
    for candidate in (os.environ.get('UNIXNU_IOS_SDKROOT'),
                      str(WORKSPACE / 'clt-ios-toolchain/iPhoneOS.sdk')):
        if candidate and Path(candidate).is_dir():
            return str(candidate)
    raise SystemExit('iPhoneOS SDK not found for assembly compilation')


def objcopy():
    for cand in (shutil.which('llvm-objcopy'),
                 '/opt/homebrew/opt/llvm@23/bin/llvm-objcopy',
                 '/opt/homebrew/opt/llvm/bin/llvm-objcopy'):
        if cand and Path(cand).is_file():
            return cand
    raise SystemExit('llvm-objcopy not found')


def late_object(obj, symbol, dest):
    run([objcopy(), '--remove-section=__DATA,__mod_init_func',
         f'--globalize-symbol={symbol}', str(obj), str(dest)])
    return dest


def record_command(record_path, source, destination, extra):
    record = json.loads(Path(record_path).read_text().strip().rstrip(','))
    args = record['arguments']
    cmd, i = [], 0
    while i < len(args):
        value = args[i]
        if value == record['file']:
            cmd.append(str(source))
        elif value == '-o':
            cmd += ['-o', str(destination)]
            i += 1
        elif value in ('-MF', '-MT', '-MJ') or (value == '-MQ' and '-MF' in extra):
            i += 1
        elif value == '-Xclang' and i + 1 < len(args) and args[i + 1].startswith('-W'):
            i += 1
        elif not value.startswith('-W') and value not in ('-MD', '-MP'):
            cmd.append(value)
        i += 1
    extra_flags = ['-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                   '-Wno-unnecessary-virtual-specifier', '-Wno-c99-designator',
                   '-Wno-reorder-init-list', '-Wno-deprecated-enum-enum-conversion',
                   '-I', str(ROOT / '.cache/xnu-work/osfmk'), '-I', str(KITS),
                   '-I', str(DRIVERS / 'QcomGeniSpi')]
    cmd += extra_flags + list(extra)
    return cmd, record['directory']


def compile_source(record_path, source, destination, extra=()):
    cmd, cwd = record_command(record_path, source, destination, extra)
    result = subprocess.run(cmd, cwd=cwd, env=CLEAN_ENV, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    Path(destination).with_suffix('.log').write_text(result.stdout)
    if result.returncode:
        raise SystemExit(f'{Path(source).name}: compile failed\n{result.stdout[-6000:]}')
    check_object(Path(destination).read_bytes(), Path(source).name)
    return destination


def compile_cpp(source, destination, extra=()):
    return compile_source(CPP_RECORD, source, destination, extra)


def compile_c(source, destination, record=C_RECORD, extra=()):
    return compile_source(record, source, destination, extra)


def macho(data):
    if len(data) >= 12 and struct.unpack_from('<I', data, 8)[0] & 0xff == 2:
        data = data[:8] + bytes(4) + data[12:]
    magic, cpu, _, _, count = struct.unpack_from('<5I', data)
    require(magic == 0xfeedfacf and cpu == 0x100000c, 'arm64 Mach-O object')
    commands, segments, offset = [], [], 32
    for _ in range(count):
        command, size = struct.unpack_from('<2I', data, offset)
        commands.append((command, offset, size))
        if command == 0x19:
            nsects = struct.unpack_from('<I', data, offset + 64)[0]
            sections = []
            for i in range(nsects):
                at = offset + 72 + 80 * i
                va, length, fileoff = struct.unpack_from('<QQI', data, at + 32)
                sections.append({'name': data[at:at + 16].rstrip(b'\0').decode(), 'va': va,
                                 'size': length, 'fileoff': fileoff, 'command_offset': at})
            segments.append({'sections': sections})
        offset += size
    return {'commands': commands, 'segments': segments}


def object_symbols(data):
    commands = macho(data)['commands']
    st = next(p for c, p, _ in commands if c == 2)
    sy, count, strings, _ = struct.unpack_from('<4I', data, st + 8)
    found = []
    for i in range(count):
        ix, kind, _, _, va = struct.unpack_from('<IBBHQ', data, sy + i * 16)
        found.append((data[strings + ix:data.index(b'\0', strings + ix)].decode(), va, kind))
    return found


def object_vtable(data, found, name, count):
    va = next(v for n, v, _ in found if n == name)
    entries = {}
    for segment in macho(data)['segments']:
        for sec in segment['sections']:
            if sec['va'] <= va < sec['va'] + sec['size']:
                ro, rc = struct.unpack_from('<2I', data, sec['command_offset'] + 56)
                for i in range(rc):
                    offset, bits = struct.unpack_from('<2I', data, ro + i * 8)
                    if bits >> 27 & 1 and bits >> 25 & 3 == 3 and bits >> 28 == 11:
                        entries[sec['va'] + offset] = (found[bits & 0xffffff][0],
                                                       struct.unpack_from('<Q', data, sec['fileoff'] + offset)[0])
    return [entries.get(va + 16 + i * 8) for i in range(count)]


def discriminator(name):
    mask = (1 << 64) - 1
    rotl = lambda x, b: ((x << b) | (x >> (64 - b))) & mask  # noqa: E731
    key = bytes([0xb5, 0xd4, 0xc9, 0xeb, 0x79, 0x10, 0x4a, 0x79, 0x6f, 0xec, 0x8b, 0x1b, 0x42, 0x87, 0x81, 0xd4])
    k0, k1 = struct.unpack('<2Q', key)
    v = [0x736f6d6570736575 ^ k0, 0x646f72616e646f6d ^ k1, 0x6c7967656e657261 ^ k0, 0x7465646279746573 ^ k1]

    def rounds(n):
        for _ in range(n):
            v[0] = (v[0] + v[1]) & mask; v[1] = rotl(v[1], 13) ^ v[0]; v[0] = rotl(v[0], 32)
            v[2] = (v[2] + v[3]) & mask; v[3] = rotl(v[3], 16) ^ v[2]
            v[0] = (v[0] + v[3]) & mask; v[3] = rotl(v[3], 21) ^ v[0]
            v[2] = (v[2] + v[1]) & mask; v[1] = rotl(v[1], 17) ^ v[2]; v[2] = rotl(v[2], 32)
    data = name.encode()
    full = len(data) & ~7
    for i in range(0, full, 8):
        m = struct.unpack_from('<Q', data, i)[0]
        v[3] ^= m; rounds(2); v[0] ^= m
    b = len(data) << 56 & mask
    for i, c in enumerate(data[full:]):
        b |= c << (8 * i)
    v[3] ^= b; rounds(2); v[0] ^= b; v[2] ^= 0xff; rounds(4)
    return (v[0] ^ v[1] ^ v[2] ^ v[3]) % 0xffff + 1


def compile_asm(stem, directory, text, addresses=None):
    path = directory / f'{stem}.S'
    path.write_text(text)
    obj = directory / f'{stem}.o'
    sdk = sdk_path()
    clang = shutil.which('clang') or '/usr/bin/clang'
    run([clang, '-target', TRIPLE, '-isysroot', sdk, '-c', str(path), '-o', str(obj)])
    if addresses is not None:
        addr_path = directory / f'{stem}-addresses.S'
        addr_path.write_text(addresses)
        addr_obj = directory / f'{stem}-addresses.o'
        run([clang, '-target', TRIPLE, '-isysroot', sdk, '-c', str(addr_path), '-o', str(addr_obj)])
        return obj, addr_obj
    return obj, None


# ---------------------------------------------------------------------------
# 1. Legacy display archive (legacy-display-24A446.json, 379 slots, iOS ABI)
# ---------------------------------------------------------------------------
display_path, abi = fixture('legacy-display')
BASE = abi.get('base_slots', 168)
slide = int(abi['collection_slide'], 16)
slots = [(int(t, 16), int(d, 16)) for t, d in abi['slots']]
D, R = abi['display'], abi['request']
PROTOTYPES = {
    'isMainDisplay': 'bool isMainDisplay()',
    'getDotPitch': 'IOReturn getDotPitch(uint32_t *)',
    'supportedFrameInfo': 'IOReturn supportedFrameInfo(uint32_t,uint32_t *,char *,uint32_t *)=0',
    'getDisplayDimensions': 'void getDisplayDimensions(uint32_t *,uint32_t *)',
    'startHardware': 'bool startHardware()',
    'kickSwapQueue': 'void kickSwapQueue()',
    'completeCurrentSwap': 'void completeCurrentSwap()',
    'validateSwap': 'bool validateSwap(const OriginalLegacySwapRequest *)',
    'getRefreshAttributes': 'bool getRefreshAttributes(uint64_t *,bool)',
    'collectCompletionReports': 'IOReturn collectCompletionReports(uint32_t,void *,uint32_t *,uint32_t)=0',
    'applyStateRequest': 'int applyStateRequest(OriginalLegacyStateRequest *,bool)',
    'cancelSwapsAfterTimeout': 'bool cancelSwapsAfterTimeout()',
    'create_default_fb_surface': 'void create_default_fb_surface()',
    'protectionBits': 'uint64_t protectionBits()',
}
PROTOTYPES = abi.get('prototypes', PROTOTYPES)
by_slot = {slot: name for name, slot in abi['methods'].items()}
PURE_TARGET = int(abi['pure_target'], 16) if 'pure_target' in abi else slots[214][0]
pure = {i for i, (t, _) in enumerate(slots) if t == PURE_TARGET}
renames = []
for base_name, (name, suffix) in abi['names'].items():
    mangled = f'_ZN25IOMobileFramebufferLegacy{len(name)}{name}{suffix}'
    slot = abi['methods'].get(base_name) or int(base_name[len('opaque'):])
    require(discriminator(mangled) == slots[slot][1], f'Reviewed name {name} has the diversity of slot {slot}')
    renames.append(f'#define {base_name} {name}\n')
leaves = ' '.join(f'LEAF({i})' for i in abi['leaves'])
protection_define = '#define NATIVE_LEGACY_PROTECTION_BITS 1\n' if 'protectionBits' in abi['methods'] else ''

header = f'''// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <IOKit/IOService.h>
#include <libkern/libkern.h>
extern "C" OSObject *native_legacy_default_surface_create(OSObject *,uint32_t,uint32_t);
struct OriginalLegacySwapRequest;
struct OriginalLegacyStateRequest {{uint32_t skipRequested,requested,skipPowered,powered;uint8_t changed;uint8_t pad[11];}};
static constexpr unsigned kLegacyVsyncClients={D['vsync_clients']};
static constexpr unsigned kRequestRect0={R['rect0']},kRequestRect1={R['rect1']},kRequestMasks={R['masks']},kRequestOptions={R['options']},kRequestDims={R['dims']},kRequestSurfaces={R['surfaces']},kRequestNext={R['next']};
static constexpr unsigned kDisplayCurrent={D['current']},kDisplayHead={D['head']};
#define NATIVE_LEGACY_LEAVES(LEAF) {leaves}
#define NATIVE_LEGACY_DEFAULT_SURFACE 1
#define NATIVE_LEGACY_CANCEL_SWAPS 1
{protection_define}static constexpr unsigned kLegacyDefaultSurface={D['default_surface']};
{''.join(renames)}class IOMobileFramebufferLegacy : public IOService {{
 OSDeclareAbstractStructors(IOMobileFramebufferLegacy)
 unsigned char originalPrivate[{abi['instance_size']}-sizeof(IOService)];
public:
 bool installDefaultSurface(uint32_t width,uint32_t height) {{
  auto self=reinterpret_cast<unsigned char *>(this);
  OSObject *root=nullptr,*surface=nullptr;
  memcpy(&surface,self+kLegacyDefaultSurface,sizeof(surface));
  if(surface)return true;
  memcpy(&root,self+{D['surface_root']},sizeof(root));
  if(!root)return false;
  surface=native_legacy_default_surface_create(root,width,height);
  if(!surface)return false;
  memcpy(self+kLegacyDefaultSurface,&surface,sizeof(surface));
  return true;
 }}
 void installBootDimensions(uint32_t width,uint32_t height) {{
  memcpy(reinterpret_cast<unsigned char *>(this)+{D['width']},&width,4);memcpy(reinterpret_cast<unsigned char *>(this)+{D['height']},&height,4);
 }}
 const OriginalLegacySwapRequest *pendingSwapRequest() const {{
  const OriginalLegacySwapRequest *request=nullptr;
  memcpy(&request,reinterpret_cast<const unsigned char *>(this)+{D['head']},sizeof(request));return request;
 }}
 const OriginalLegacySwapRequest *queuedAfter(const OriginalLegacySwapRequest *request) const {{
  if(!request)return nullptr;
  const OriginalLegacySwapRequest *next=nullptr;
  memcpy(&next,reinterpret_cast<const unsigned char *>(request)+kRequestNext,sizeof(next));return next;
 }}
 bool activateOnlyPendingSwap(const OriginalLegacySwapRequest *request) {{
  auto self=reinterpret_cast<unsigned char *>(this);
  auto bytes=reinterpret_cast<const unsigned char *>(request);
  const void *current=nullptr,*head=nullptr,*tail=nullptr,*next=nullptr,*previous=nullptr;
  memcpy(&current,self+{D['current']},8);memcpy(&head,self+{D['head']},8);memcpy(&tail,self+{D['tail']},8);
  if(!request || current || head!=request)return false;
  memcpy(&next,bytes+{R['next']},8);memcpy(&previous,bytes+{R['prev']},8);
  if(previous!=self+{D['head']})return false;
  if(next) {{
   const void *link=self+{D['head']};
   memcpy(const_cast<unsigned char *>(reinterpret_cast<const unsigned char *>(next))+{R['prev']},&link,8);
  }} else if(tail!=bytes+{R['next']})return false;
  memcpy(self+{D['current']},&request,8);
  if(next) {{memcpy(self+{D['head']},&next,8);}}
  else {{const void *empty=nullptr,*emptyTail=self+{D['head']};memcpy(self+{D['head']},&empty,8);memcpy(self+{D['tail']},&emptyTail,8);}}
  return true;
 }}
 void free() override;
 bool init(OSDictionary *properties=nullptr) override;
 IOReturn setProperties(OSObject *) override;
 void systemWillShutdown(IOOptionBits) override;
 IOService *probe(IOService *,SInt32 *) override;
 bool start(IOService *) override;
 void stop(IOService *) override;
 IOWorkLoop *getWorkLoop() const override;
 IOReturn newUserClient(task_t,void *,UInt32,IOUserClient **) override;
 IOReturn setPowerState(unsigned long,IOService *) override;
'''
for i in range(BASE, len(slots)):
    if i in by_slot:
        header += f' virtual {PROTOTYPES[by_slot[i]]};\n'
    elif i in pure:
        header += f' virtual __attribute__((noreturn)) void opaque{i}()=0;\n'
    else:
        header += f' virtual __attribute__((deprecated("Unclassified ABI: never call from source"))) void opaque{i}();\n'
header += f'}};\nstatic_assert(sizeof(IOMobileFramebufferLegacy)=={abi["instance_size"]},"Actual original instance extent");\n'
(OUT / 'OriginalLegacyFramebufferABI.h').write_text(header)

# Stage NativeLegacyDisplay.cpp with TB321FU physical boot framebuffer + MDSS VBlank IRQ.
display_src = OUT / 'NativeLegacyDisplay.cpp'
disp_txt = (DRIVERS / 'GopFramebuffer/NativeLegacyDisplay.cpp').read_text()

for old_s, new_s in (
    ('!(native_ufs_dpu_state>>31)', '(native_ufs_dpu_state & 0xffffff00U) != 0x80000000U'),
    ('static constexpr uint32_t kVig[2]={0x4000,0x6000},kCtlFlush=0x15018,kBootIova=0xb8000000U,kBootStride=0x2fa0;',
     'static constexpr uint32_t kVig[2]={0x4000,0x6000},kCtlFlush=0x15018,kBootIova=0xd5100000U,kBootStride=6400U;'),
    ('slot.memory->complete();OSSafeReleaseNULL(slot.memory);OSSafeReleaseNULL(slot.surface);',
     'native_ufs_dpu_map(unsigned(pick),nullptr,0);slot.memory->complete();OSSafeReleaseNULL(slot.memory);OSSafeReleaseNULL(slot.surface);'),
    ('shadowValid=false;pendingSlot=slot;latchRequest=request;transferred=true;',
     'shadowValid=false;pendingSlot=slot;latchRequest=request;tbDpuSetVblankIrq(true);transferred=true;'),
    ('const OriginalLegacySwapRequest *request=latchRequest;latchRequest=nullptr;',
     'const OriginalLegacySwapRequest *request=latchRequest;latchRequest=nullptr;tbDpuSetVblankIrq(false);'),
):
    require(old_s in disp_txt, f'Expected display scanout anchor in NativeLegacyDisplay.cpp: {old_s}')
    disp_txt = disp_txt.replace(old_s, new_s)

dpu_irq_helpers = '''
extern "C" IOReturn armcpu_spi_attach_owned(uint32_t,void(*)(void*),void*,uint32_t*) __attribute__((weak_import));
extern "C" IOReturn armcpu_spi_mask_owned(uint32_t,void*,bool) __attribute__((weak_import));
static IOMemoryMap *gTbMdssMap=nullptr;
static IOMemoryMap *gTbMdpIrqMap=nullptr;
static volatile uint32_t *volatile gTbDpuMdss=nullptr;
static volatile uint32_t *volatile gTbDpuMdp=nullptr;
static IOInterruptEventSource *volatile gTbDpuVblankSource=nullptr;
static void (*volatile gTbDpuClientCb)(void *)=nullptr;
static void *volatile gTbDpuClientCtx=nullptr;
static IOSimpleLock *gTbDpuIrqLock=nullptr;
static volatile uint32_t gTbDpuIrqInitDone=0,gTbDpuIrqEnabled=0,gTbDpuIrqCount=0,gTbDpuIrqEmpty=0,gTbDpuIrqStorm=0,gTbDpuIrqHits=0;
static volatile uint32_t gTbDpuHasLatch=0,gTbDpuClientArmed=0;
static volatile uint32_t gTbDpuIrqLastHw=0,gTbDpuIrqLastSt=0,gTbDpuTopEnBase=0;
static volatile uint64_t gTbDpuVblankAbs=0;
static uint32_t gTbDpuLatchMerged=0,gTbDpuLatchCallbacks=0;
extern "C" {uint32_t tb321fu_vblank_relocks=0;}
extern "C" void tb321fu_ipados27_latch_stats(uint32_t out[4]) {
    out[0]=__atomic_load_n(&gTbDpuLatchMerged,__ATOMIC_RELAXED);
    out[1]=__atomic_load_n(&gTbDpuLatchCallbacks,__ATOMIC_RELAXED);
    out[2]=uint32_t(__atomic_load_n(&native_legacy_latch_stats[0],__ATOMIC_RELAXED));
    out[3]=uint32_t(__atomic_load_n(&native_legacy_latch_stats[1],__ATOMIC_RELAXED));
}
static uint32_t gTbDpuIrqCookie=0;
static constexpr uint32_t kTbDpuMdssSpiIntid=115u;
static constexpr uint32_t kTbDpuMdssHwIntrStatus=0x10u;
static constexpr uint32_t kTbDpuTopIntrEn=0x010u;
static constexpr uint32_t kTbDpuTopIntrSt=0x014u;
static constexpr uint32_t kTbDpuTopIntrClr=0x018u;
static constexpr uint32_t kTbDpuIntfVsyncBit=(1u<<27);
static void tbDpuApplyVblankMask() {
    if(__atomic_load_n(&gTbDpuIrqEnabled,__ATOMIC_ACQUIRE)==0u ||
       __atomic_load_n(&gTbDpuIrqStorm,__ATOMIC_ACQUIRE)!=0u)return;
    volatile uint32_t *mdp=__atomic_load_n(&gTbDpuMdp,__ATOMIC_ACQUIRE);
    if(!mdp || !gTbDpuIrqLock)return;
    IOInterruptState st=IOSimpleLockLockDisableInterrupt(gTbDpuIrqLock);
    const bool want=(__atomic_load_n(&gTbDpuClientArmed,__ATOMIC_ACQUIRE)!=0u) ||
                    (__atomic_load_n(&gTbDpuHasLatch,__ATOMIC_ACQUIRE)!=0u);
    const uint32_t base=__atomic_load_n(&gTbDpuTopEnBase,__ATOMIC_RELAXED);
    if(want) {
        mdp[kTbDpuTopIntrClr/4]=kTbDpuIntfVsyncBit;
        mdp[kTbDpuTopIntrEn/4]=base|kTbDpuIntfVsyncBit;
    } else {
        mdp[kTbDpuTopIntrEn/4]=base&~kTbDpuIntfVsyncBit;
        mdp[kTbDpuTopIntrClr/4]=kTbDpuIntfVsyncBit;
    }
    __asm__ volatile("dsb sy" ::: "memory");
    IOSimpleLockUnlockEnableInterrupt(gTbDpuIrqLock,st);
}
static void tbDpuSetVblankIrq(bool on) {
    __atomic_store_n(&gTbDpuHasLatch,on?1u:0u,__ATOMIC_RELEASE);
    tbDpuApplyVblankMask();
}
extern "C" void native_legacy_dpu_irq_stats(uint32_t out[8]) {
    if(!out)return;
    out[0]=__atomic_load_n(&gTbDpuIrqCount,__ATOMIC_RELAXED);
    out[1]=__atomic_load_n(&gTbDpuIrqEmpty,__ATOMIC_RELAXED);
    out[2]=__atomic_load_n(&gTbDpuIrqStorm,__ATOMIC_RELAXED);
    out[3]=__atomic_load_n(&gTbDpuIrqHits,__ATOMIC_RELAXED);
    out[4]=__atomic_load_n(&gTbDpuIrqEnabled,__ATOMIC_RELAXED);
    out[5]=__atomic_load_n(&gTbDpuClientCb,__ATOMIC_ACQUIRE)?1u:0u;
    out[6]=__atomic_load_n(&gTbDpuIrqLastHw,__ATOMIC_RELAXED);
    out[7]=__atomic_load_n(&gTbDpuIrqLastSt,__ATOMIC_RELAXED);
}
static void tbDpuVsyncIrqHandler(void *cookie) {
    volatile uint32_t *mdp=__atomic_load_n(&gTbDpuMdp,__ATOMIC_ACQUIRE);
    volatile uint32_t *mdss=__atomic_load_n(&gTbDpuMdss,__ATOMIC_ACQUIRE);
    if(!mdp)return;
    const uint32_t st=mdp[kTbDpuTopIntrSt/4];
    const uint32_t hw=mdss?mdss[kTbDpuMdssHwIntrStatus/4]:0u;
    if(st&kTbDpuIntfVsyncBit) {
        mdp[kTbDpuTopIntrClr/4]=st&kTbDpuIntfVsyncBit;
        __asm__ volatile("dsb sy" ::: "memory");
        __atomic_store_n(&gTbDpuIrqEmpty,0u,__ATOMIC_RELAXED);
        __atomic_store_n(&gTbDpuVblankAbs,mach_absolute_time(),__ATOMIC_RELEASE);
        __atomic_add_fetch(&gTbDpuIrqCount,1u,__ATOMIC_RELEASE);
        const bool clientArmed=__atomic_load_n(&gTbDpuClientArmed,__ATOMIC_ACQUIRE)!=0u;
        const bool hasLatch=__atomic_load_n(&gTbDpuHasLatch,__ATOMIC_ACQUIRE)!=0u;
        void (*cb)(void *)=__atomic_load_n(&gTbDpuClientCb,__ATOMIC_ACQUIRE);
        if(clientArmed || hasLatch) {
            if(cb) {
                cb(__atomic_load_n(&gTbDpuClientCtx,__ATOMIC_ACQUIRE));
            } else if(hasLatch) {
                IOInterruptEventSource *src=__atomic_load_n(&gTbDpuVblankSource,__ATOMIC_ACQUIRE);
                if(src)src->interruptOccurred(nullptr,nullptr,0);
            }
        } else if(gTbDpuIrqLock) {
            IOInterruptState ist=IOSimpleLockLockDisableInterrupt(gTbDpuIrqLock);
            if(__atomic_load_n(&gTbDpuClientArmed,__ATOMIC_ACQUIRE)==0u &&
               __atomic_load_n(&gTbDpuHasLatch,__ATOMIC_ACQUIRE)==0u) {
                mdp[kTbDpuTopIntrEn/4]=__atomic_load_n(&gTbDpuTopEnBase,__ATOMIC_RELAXED)&~kTbDpuIntfVsyncBit;
                mdp[kTbDpuTopIntrClr/4]=kTbDpuIntfVsyncBit;
                __asm__ volatile("dsb sy" ::: "memory");
            }
            IOSimpleLockUnlockEnableInterrupt(gTbDpuIrqLock,ist);
        }
        return;
    }
    __atomic_store_n(&gTbDpuIrqLastHw,hw,__ATOMIC_RELAXED);
    __atomic_store_n(&gTbDpuIrqLastSt,st,__ATOMIC_RELAXED);
    if(__atomic_add_fetch(&gTbDpuIrqEmpty,1u,__ATOMIC_RELAXED)>=32u) {
        mdp[kTbDpuTopIntrEn/4]=mdp[kTbDpuTopIntrEn/4]&~kTbDpuIntfVsyncBit;
        __asm__ volatile("dsb sy" ::: "memory");
        if(&armcpu_spi_mask_owned)armcpu_spi_mask_owned(kTbDpuMdssSpiIntid,cookie,true);
        __atomic_store_n(&gTbDpuIrqStorm,1u,__ATOMIC_RELEASE);
    }
}
static bool tbDpuEnsureIrqInit(volatile uint32_t *mdpIn) {
    if(__atomic_load_n(&gTbDpuIrqInitDone,__ATOMIC_ACQUIRE)!=0u) {
        return __atomic_load_n(&gTbDpuIrqEnabled,__ATOMIC_ACQUIRE)!=0u;
    }
    unsigned dpuIrq=0u;
    PE_parse_boot_argn("nt01-dpu-irq",&dpuIrq,sizeof(dpuIrq));
    if(dpuIrq==0u || !&armcpu_spi_attach_owned) {
        __atomic_store_n(&gTbDpuIrqInitDone,1u,__ATOMIC_RELEASE);
        return false;
    }
    IODeviceMemory *mdssMem=IODeviceMemory::withRange(0xae00000,0x1000);
    gTbMdssMap=mdssMem?mdssMem->map(kIOMapAnywhere|kIOMapInhibitCache):nullptr;
    if(mdssMem)mdssMem->release();
    volatile uint32_t *mdss=gTbMdssMap?reinterpret_cast<volatile uint32_t *>(gTbMdssMap->getVirtualAddress()):nullptr;
    volatile uint32_t *mdp=mdpIn;
    if(!mdp) {
        IODeviceMemory *mdpMem=IODeviceMemory::withRange(0xae01000,0x1000);
        gTbMdpIrqMap=mdpMem?mdpMem->map(kIOMapAnywhere|kIOMapInhibitCache):nullptr;
        if(mdpMem)mdpMem->release();
        mdp=gTbMdpIrqMap?reinterpret_cast<volatile uint32_t *>(gTbMdpIrqMap->getVirtualAddress()):nullptr;
    }
    const uint32_t hw0=mdss?mdss[kTbDpuMdssHwIntrStatus/4]:0xffffffffu;
    const uint32_t topen0=mdp?mdp[kTbDpuTopIntrEn/4]:0xffffffffu;
    if(mdss && mdp && hw0==0u) {
        if(!gTbDpuIrqLock)gTbDpuIrqLock=IOSimpleLockAlloc();
        __atomic_store_n(&gTbDpuTopEnBase,topen0&~kTbDpuIntfVsyncBit,__ATOMIC_RELEASE);
        __atomic_store_n(&gTbDpuMdp,mdp,__ATOMIC_RELEASE);
        __atomic_store_n(&gTbDpuMdss,mdss,__ATOMIC_RELEASE);
        mdp[kTbDpuTopIntrEn/4]=topen0&~kTbDpuIntfVsyncBit;
        mdp[kTbDpuTopIntrClr/4]=kTbDpuIntfVsyncBit;
        __asm__ volatile("dsb sy" ::: "memory");
        uint32_t prior=0u;
        IOReturn rc=armcpu_spi_attach_owned(kTbDpuMdssSpiIntid,tbDpuVsyncIrqHandler,&gTbDpuIrqCookie,&prior);
        if(rc==kIOReturnSuccess) {
            __atomic_store_n(&gTbDpuIrqEnabled,1u,__ATOMIC_RELEASE);
        }
        IOLog("NT01_DPU_IRQ_INIT en=%u gated=1 hw0=0x%x rc=0x%x prior=0x%x topen=0x%x->0x%x\\n",
              dpuIrq,hw0,unsigned(rc),prior,topen0,mdp[kTbDpuTopIntrEn/4]);
    }
    __atomic_store_n(&gTbDpuIrqInitDone,1u,__ATOMIC_RELEASE);
    return __atomic_load_n(&gTbDpuIrqEnabled,__ATOMIC_ACQUIRE)!=0u;
}
extern "C" int sheng_dpu_vblank_register(void (*cb)(void *), void *ctx) {
    if(!cb) {
        __atomic_store_n(&gTbDpuClientCb,static_cast<void (*)(void *)>(nullptr),__ATOMIC_RELEASE);
        __atomic_store_n(&gTbDpuClientCtx,static_cast<void *>(nullptr),__ATOMIC_RELEASE);
        __atomic_store_n(&gTbDpuClientArmed,0u,__ATOMIC_RELEASE);
        tbDpuApplyVblankMask();
        return 0;
    }
    if(!tbDpuEnsureIrqInit(nullptr))return -1;
    __atomic_store_n(&gTbDpuClientCtx,ctx,__ATOMIC_RELEASE);
    __atomic_store_n(&gTbDpuClientCb,cb,__ATOMIC_RELEASE);
    return 0;
}
extern "C" void sheng_dpu_vblank_arm(bool enable) {
    __atomic_store_n(&gTbDpuClientArmed,enable?1u:0u,__ATOMIC_RELEASE);
    tbDpuApplyVblankMask();
}
extern "C" uint64_t sheng_dpu_vblank_last_abs(void) {
    return __atomic_load_n(&gTbDpuVblankAbs,__ATOMIC_ACQUIRE);
}
'''
old_cls_anchor = 'static NativeLegacyDisplay *gDirectDisplay=nullptr;'
require(old_cls_anchor in disp_txt, 'Expected gDirectDisplay anchor in NativeLegacyDisplay.cpp')
disp_txt = disp_txt.replace(old_cls_anchor, old_cls_anchor + dpu_irq_helpers, 1)

old_fence_cb = '''    static void fenceWakeFired(OSObject *owner,IOInterruptEventSource *,int) {
        static_cast<NativeLegacyDisplay *>(owner)->fenceTick(true);
    }'''
new_fence_cb = '''    static void fenceWakeFired(OSObject *owner,IOInterruptEventSource *,int) {
        static_cast<NativeLegacyDisplay *>(owner)->fenceTick(true);
    }
    static void tbVblankWakeFired(OSObject *owner,IOInterruptEventSource *,int) {
        auto *d=static_cast<NativeLegacyDisplay *>(owner);
        const uint64_t vb=__atomic_load_n(&gTbDpuVblankAbs,__ATOMIC_ACQUIRE);
        if(vb)d->vsyncPllAnchor=vb;
        if(d->latchRequest) {
            __atomic_add_fetch(&gTbDpuIrqHits,1u,__ATOMIC_RELAXED);
            d->latchTick(vb);
            if(!d->latchRequest && d->latchTimer)d->latchTimer->cancelTimeout();
        }
    }'''
require(old_fence_cb in disp_txt, 'Expected fenceWakeFired anchor in NativeLegacyDisplay.cpp')
disp_txt = disp_txt.replace(old_fence_cb, new_fence_cb, 1)

old_direct_done = '''        directOn=true;
        __atomic_store_n(&gDirectDisplay,this,__ATOMIC_RELEASE);
    }'''
new_direct_done = '''        directOn=true;
        __atomic_store_n(&gDirectDisplay,this,__ATOMIC_RELEASE);
        if(tbDpuEnsureIrqInit(mdp)) {
            if(!gopHwVblank && !__atomic_load_n(&gTbDpuVblankSource,__ATOMIC_ACQUIRE)) {
                IOInterruptEventSource *src=IOInterruptEventSource::interruptEventSource(this,&NativeLegacyDisplay::tbVblankWakeFired);
                if(src && loop->addEventSource(src)==kIOReturnSuccess) {
                    src->enable();
                    __atomic_store_n(&gTbDpuVblankSource,src,__ATOMIC_RELEASE);
                } else {
                    OSSafeReleaseNULL(src);
                }
            }
            tbDpuApplyVblankMask();
        }
    }'''
require(old_direct_done in disp_txt, 'Expected directOn=true anchor in NativeLegacyDisplay.cpp')
disp_txt = disp_txt.replace(old_direct_done, new_direct_done, 1)

old_hwvb_latch = '        if(latchRequest){if(latchTimer)latchTimer->cancelTimeout();latchTick();}'
new_hwvb_latch = '        if(latchRequest){__atomic_add_fetch(&gTbDpuIrqHits,1u,__ATOMIC_RELAXED);if(latchTimer)latchTimer->cancelTimeout();latchTick(hwTs);}'
require(old_hwvb_latch in disp_txt, 'Expected hwVblankTick latchRequest anchor in NativeLegacyDisplay.cpp')
disp_txt = disp_txt.replace(old_hwvb_latch, new_hwvb_latch, 1)

def display_once(old, new):
    global disp_txt
    require(disp_txt.count(old) == 1, f'Expected one display anchor: {old[:80]}')
    disp_txt = disp_txt.replace(old, new, 1)


display_once('static uint8_t *halfTable() {',
             '#include "Tb321fuDisplayPerf27.h"\nstatic uint8_t *halfTable() {')
display_once('IOMalloc(32768)', 'IOMalloc(65536)')
display_once('IOFree(made,32768)', 'IOFree(made,65536)')
display_once('if(!made)return nullptr;\n    unsigned mode=1;PE_parse_boot_argn("fb-half"',
             'if(!made)return nullptr;\n    memset(made+32768,0,32768);\n    unsigned mode=1;PE_parse_boot_argn("fb-half"')
display_once('    const uint8_t *table=halfTable();', '''    const uint8_t *table=halfTable();
    if(tb_video::get(tb_video::Mode) && table &&
       tb321fu::halfBlit(dst,dstLength,dstStride,src,srcLength,srcStride,width,height,table))return true;''')
display_once('    void startDirect() {', '''    bool tbVblank25=false,tbObserveRepeat25=false,tbShortRetry25=false;
    bool tbEdgePhase25=false;
    uint64_t tbRetryEdge25=0;
    tb_repeat25::Trace tbRepeatTrace25={};
    // The ordinary confirmation already checked ownership, DMA and both
    // counters. This affects only the next check, never its acceptance.
    __attribute__((noinline)) bool tbFirstIrqWait25(uint64_t edge,uint64_t now) {
        return tbRepeatTrace25.firstWait() && tbRepeat.issued && tbRepeat.valid &&
            tbRepeatTrace25.current==tbRepeat.seq && primary && directOn && !directBoot &&
            !backendActive && traceGpuComplete && !tb_video::blocked && !tb_video::timedOut &&
            !gPanelBlanked && !__atomic_load_n(&native_legacy_panel_off,__ATOMIC_ACQUIRE) &&
            latchPollAbs && latchPollAbs<=vsyncInterval/4 && edge>latchStart &&
            edge<=now && now-edge<=latchPollAbs &&
            __atomic_load_n(&gTbDpuIrqEnabled,__ATOMIC_ACQUIRE) &&
            !__atomic_load_n(&gTbDpuIrqStorm,__ATOMIC_ACQUIRE) &&
            !__atomic_load_n(&gTbDpuIrqEmpty,__ATOMIC_ACQUIRE) &&
            __atomic_load_n(&gTbDpuHasLatch,__ATOMIC_ACQUIRE) &&
            __atomic_load_n(&gTbDpuVblankAbs,__ATOMIC_ACQUIRE)==edge;
    }
    void startDirect() {
        if(primary) {
            tb_video::start();
            unsigned vb=0;
            if(tb_video::probe==2 && tb_video::get(tb_video::Mode)==3)
                PE_parse_boot_argn("tb-vb",&vb,sizeof(vb));
            tbVblank25=vb==1;
            tbEdgePhase25=false;
            tbRetryEdge25=0;
            if(tb_video::probe==2 && tb_video::repeatEnabled()) {
                unsigned live=0,seconds=0;
                PE_parse_boot_argn("tb-live",&live,sizeof(live));
                PE_parse_boot_argn("tb321fu-capture-sec",&seconds,sizeof(seconds));
                if(!seconds)PE_parse_boot_argn("autoreset",&seconds,sizeof(seconds));
                tbObserveRepeat25=live==1 && seconds>=75 && seconds<=95;
                unsigned rr=0;
                if(tbObserveRepeat25)PE_parse_boot_argn("tb-rr",&rr,sizeof(rr));
                tbShortRetry25=rr==1;
                unsigned ep=0;
                if(tbObserveRepeat25 && !rr && !vb)PE_parse_boot_argn("tb-ep",&ep,sizeof(ep));
                tbEdgePhase25=ep==1;
            }
        }''')
# Avoid reading a live GPU allocation for the old periodic centre-pixel log.
first = disp_txt.index('        noteSurface(surface,memory);\n        if(half) {')
last = disp_txt.index('        if(nativeFull && directOn && !half && !gpuBypass && latchRequest)', first)
disp_txt = disp_txt[:first] + '''        noteSurface(surface,memory);
        if(half && nativeFull && primary) {
            tb_video::set(tb_video::Stride,uint32_t(sourceStride));
            tb_video::set(tb_video::Allocation,uint32_t(allocation));
            if(directOn && !tb_video::get(tb_video::Hw))
                tb_video::set(tb_video::Hw,tb_video::inspect(mdp));
        }
''' + disp_txt[last:]
display_once('if(!nativeFull && directOn && fenceTimer && !latchRequest)',
             'if((!nativeFull || half) && directOn && fenceTimer && !latchRequest)')
display_once('if(!fenceFor && !stagedRequest && !transferred)return;',
             'if(!fenceFor && (!stagedRequest || stagedReady))return;')
display_once('            fenceWatchArmed=false;\n            if(fenceFor)native_legacy_e1_stats[12]',
             '            disarmFenceWatch();\n            if(fenceFor)native_legacy_e1_stats[12]')
display_once('            d->latchRequest=nullptr;d->pendingSlot=-1;',
             '''            if(d->latchRequest)tbDpuSetVblankIrq(false);
            d->latchRequest=nullptr;
            if(d->directBoot || !tb_video::enabled())d->pendingSlot=-1;
            ''')
display_once('        latchRequest=nullptr;pendingSlot=-1;pendingE1={};',
             '''        if(latchRequest)tbDpuSetVblankIrq(false);
        latchRequest=nullptr;
        if(directBoot || !tb_video::enabled())pendingSlot=-1;
        pendingE1={};''')
timing = 'native_legacy_copy_timing_observed(copyEnd-copyStart,length);}'
display_once(timing + '\n            shadowValid=false;OSSafeReleaseNULL(source);transferred=true;countFormat(9);',
             timing[:-1] + 'tb_video::cpu(copyEnd-copyStart);}\n            shadowValid=false;OSSafeReleaseNULL(source);transferred=true;countFormat(9);')

# FP16 is opt-in. Only full linear frames can enter the hardware path. Do not
# allow the BGRA pipeline to pre-stage against a different live pipe format.
display_once('    void flip(uint32_t iova,uint32_t stride,const DirectSlot *slot=nullptr) {',
             '''#define TB321FU_REPEAT25_FRAMES(a,b) do { if(tbObserveRepeat25)tbRepeatTrace25.frames(a,b); } while(0)
#include "Tb321fuFp16Display.inc"
#undef TB321FU_REPEAT25_FRAMES
    void flip(uint32_t iova,uint32_t stride,const DirectSlot *slot=nullptr) {''')
display_once('gopDirectPipeline=(pipeMode!=0);', 'gopDirectPipeline=(pipeMode!=0) && !tb_video::enabled();')
display_once('if(nativeFull && directOn && !half && !gpuBypass && !latchRequest) {',
             'if(nativeFull && directOn && !half && !gpuBypass && !latchRequest && !tb_video::enabled()) {')
display_once('if((!nativeFull || half) && directOn && fenceTimer && !latchRequest)',
             'if((!nativeFull || half || tb_video::enabled()) && directOn && fenceTimer && !latchRequest)')
display_once('''        if(snapshotPin.deferFallbackKickIfActive())return;
        if(&sheng_display_standby_wait_awake)sheng_display_standby_wait_awake();
        directToBoot();''',
             '''        if(snapshotPin.deferFallbackKickIfActive())return;
        if(tb_video::ready() && primary && half && nativeFull && !gpuBypass &&
           tbPresentHalf(request,surface,memory,width,height,sourceStride,allocation))return;
        if(&sheng_display_standby_wait_awake)sheng_display_standby_wait_awake();
        if(!tb_video::enabled())directToBoot();''')
display_once('            directToBoot();\n            noteScanTaken(request,&scanBlank);',
             '            if(!tb_video::enabled())directToBoot();\n            noteScanTaken(request,&scanBlank);')
# When the panel is still on a pinned FP16 surface, finish the entire fallback
# frame before displaying GOP. An asynchronous GPU offer cannot do that here.
display_once('if(nativeFull && !gpuBypass && native_legacy_gpu_offer(',
             'if(nativeFull && !gpuBypass && (directBoot || !tb_video::enabled()) && native_legacy_gpu_offer(')
display_once('            shadowValid=false;\n            transferred=true;\n            native_legacy_frame_observed(1,',
             '''            if(tb_video::enabled() && !directToBoot()) {
                native_legacy_transfer_observed(kIOReturnNotReady,request,0);return;
            }
            shadowValid=false;
            transferred=true;
            native_legacy_frame_observed(1,''')
for copy_tail in (
    '            shadowValid=false;OSSafeReleaseNULL(source);transferred=true;countFormat(half?9:8);',
    '            shadowValid=false;OSSafeReleaseNULL(source);transferred=true;countFormat(9);',
    '        OSSafeReleaseNULL(source);transferred=true;countFormat(8);',
):
    indent = copy_tail[:len(copy_tail)-len(copy_tail.lstrip())]
    display_once(copy_tail, indent + 'if(tb_video::enabled() && !directToBoot()) {\n' +
                 indent + '    OSSafeReleaseNULL(source);native_legacy_transfer_observed(kIOReturnNotReady,request,0);return;\n' +
                 indent + '}\n' + copy_tail)
display_once('''    void directToBoot() {
        latchCoarseWake=false;
        if(!directOn || directBoot)return;''', '''    bool directToBoot() {
        latchCoarseWake=false;
        if(!directOn || directBoot)return true;''')
display_once('''        flip(kBootIova,kBootStride);directBoot=true;shownSlot=-1;
        native_legacy_direct[8]=native_legacy_direct[8]+1;''',
             '''        if(tb_video::enabled()) {
            if(tbRestore())return true;
            tb_video::blocked=true;tb_video::reason(4096u);
            return false;
        }
        flip(kBootIova,kBootStride);directBoot=true;shownSlot=-1;
        native_legacy_direct[8]=native_legacy_direct[8]+1;
        return true;''')
display_once('        const native_latch::Plan plan=native_latch::planArm(cfg,vsyncPllAnchor,now,initial);',
             '''        auto plan=native_latch::planArm(cfg,vsyncPllAnchor,now,initial);
        if(initial && plan.mode==native_latch::Mode::CoarseWakeAt && primary &&
           tb_video::probe!=1 && tb_video::get(tb_video::Mode)==3 &&
           !backendActive && !directBoot && !tb_video::blocked &&
           __atomic_load_n(&gTbDpuIrqEnabled,__ATOMIC_ACQUIRE) &&
           !__atomic_load_n(&gTbDpuIrqStorm,__ATOMIC_ACQUIRE) &&
           !__atomic_load_n(&gTbDpuIrqEmpty,__ATOMIC_ACQUIRE) &&
           __atomic_load_n(&gTbDpuHasLatch,__ATOMIC_ACQUIRE) &&
           tb_vb25::combine(tbVblank25,plan.deadline,cfg.leadAbs,cfg.pollAbs,cfg.vsyncInterval,
                               vsyncPllAnchor,now,__atomic_load_n(&gTbDpuVblankAbs,__ATOMIC_ACQUIRE))) {
            __atomic_fetch_add(&gTbDpuLatchMerged,1u,__ATOMIC_RELAXED);
            plan.mode=native_latch::Mode::FineWakeAt;
            plan.coarseWake=false;
        }''')
display_once('#include "NativeLatchSchedule.h"',
             '#include "NativeLatchSchedule.h"\n#include "Tb321fuFp16Timing.h"\n#include "Tb321fuRepeat25.h"')
display_once('    void latchTick() {', '    void latchTick(uint64_t irqAt=0,bool fromTimer=false) {')
display_once('static void latchFired(OSObject *owner,IOTimerEventSource *) {static_cast<NativeLegacyDisplay *>(owner)->latchTick();}',
             '''static void latchFired(OSObject *owner,IOTimerEventSource *) {
        if(tb_video::probe==2)__atomic_fetch_add(&gTbDpuLatchCallbacks,1u,__ATOMIC_RELAXED);
        static_cast<NativeLegacyDisplay *>(owner)->latchTick(0,true);
    }''')
display_once('        const uint32_t flush=mdp[kCtlFlush/4];',
             '''        // A pending flush, a second IRQ or a failed retry consumes this edge.
        const uint64_t retryEdge=tbEdgePhase25?tbRetryEdge25:0;
        if(tbEdgePhase25)tbRetryEdge25=0;
        if(tbObserveRepeat25)
            tbRepeatTrace25.begin(tbRepeat.issued && tbRepeat.valid && !tb_video::blocked ? tbRepeat.seq : 0,
                                  fromTimer,!fromTimer && irqAt>latchStart && irqAt<=latchNow);
        if(tb_video::repeatEnabled() && !tbDpuPowered()) {
            // No MMIO while suspended. Account for a long wait without
            // accepting the timer itself as a hardware confirmation.
            (void)tbConfirmed(true,ns);
            latchTimer->setTimeoutUS(16000);
            if(tbShortRetry25 || tbEdgePhase25)(void)tbRepeatTrace25.firstWait();
            return;
        }
        const uint32_t flush=mdp[kCtlFlush/4];''')
display_once('        if(pending && !late){armLatchTimer(false);return;}',
             '''        if(pending && !late){armLatchTimer(false);return;}
        if(tb_video::enabled() && !tbConfirmed(pending,ns)) {
            const bool fresh=(tbShortRetry25 || tbEdgePhase25) && tbObserveRepeat25 && !late &&
                tbFirstIrqWait25(irqAt,latchNow);
            const bool shortened=tbShortRetry25 && fresh && latchTimer->setTimeoutUS(1000)==kIOReturnSuccess;
            if(!shortened) {
                const auto armed=latchTimer->setTimeoutUS(late ? 16000 : 2000);
                if(tbEdgePhase25 && fresh && !vsyncArmed && armed==kIOReturnSuccess)tbRetryEdge25=irqAt;
            }
            if(tbObserveRepeat25 && !late)tbRepeatTrace25.finish(false);
            if(shortened)tb_repeat25::add(tb_repeat25::ShortRetries);
            return;
        }
        if(tbObserveRepeat25 && !late)tbRepeatTrace25.finish(true);''')
# GopFramebuffer 94af491449: an IRQ racing a coarse deadline is not a
# timer-only overshoot. Keep the timestamp local to this invocation so a
# nested next swap cannot inherit the previous edge or lose its own timer.
display_once('        if(native_latch::finishLatch(gopVsyncPll,pending,late,latchNow,vsyncPllAnchor,latchCoarseWake)==native_latch::LatchOutcome::CoarseOvershoot) {',
             '''        const bool phaseOk=(tbVblank25 || (tbEdgePhase25 && retryEdge)) && gopVsyncPll && gopLatch2Stage &&
            !pending && !late && !backendActive && !directBoot && !tb_video::blocked &&
            __atomic_load_n(&gTbDpuIrqEnabled,__ATOMIC_ACQUIRE) &&
            !__atomic_load_n(&gTbDpuIrqStorm,__ATOMIC_ACQUIRE) &&
            !__atomic_load_n(&gTbDpuIrqEmpty,__ATOMIC_ACQUIRE) &&
            __atomic_load_n(&gTbDpuHasLatch,__ATOMIC_ACQUIRE);
        const bool relocked=tbVblank25 && phaseOk &&
            tb_vb25::relock(true,latchStart,irqAt,latchNow,vsyncInterval,latchPollAbs,latchCoarseWake);
        bool recovered=false;
        // A software VSync client shares the anchor. Leave its timing alone.
        if(tbEdgePhase25 && phaseOk && !vsyncArmed && fromTimer && !irqAt && retryEdge<latchNow &&
           tbRepeatTrace25.followup && !tbRepeat.issued && tb_video::repeatEnabled() &&
           primary && directOn && traceGpuComplete && !tb_video::timedOut &&
           !gPanelBlanked && !__atomic_load_n(&native_legacy_panel_off,__ATOMIC_ACQUIRE)) {
            uint64_t elapsedNs=0;
            absolutetime_to_nanoseconds(latchNow-retryEdge,&elapsedNs);
            recovered=tb_vb25::retryPhase(latchStart,retryEdge,latchNow,vsyncPllAnchor,
                __atomic_load_n(&gTbDpuVblankAbs,__ATOMIC_ACQUIRE),vsyncInterval,latchPollAbs,elapsedNs,latchCoarseWake);
        }
        // tb-vb and tb-ep are mutually exclusive. Only the PLL consumes phaseTime.
        if(relocked || recovered)__atomic_fetch_add(&tb321fu_vblank_relocks,1u,__ATOMIC_RELAXED);
        const uint64_t phaseTime=recovered?retryEdge:(relocked?irqAt:latchNow);
        if(native_latch::finishLatch(gopVsyncPll,pending,late,phaseTime,vsyncPllAnchor,latchCoarseWake)==native_latch::LatchOutcome::CoarseOvershoot) {''')
display_once('        if(latchRequest && phase1){Phase1Write update;obsInc(4);}',
             '''        if(tb_video::enabled() && directOn && !directBoot) {
            tb_video::blocked=true;tb_video::reason(8192u);directToBoot();
        }
        if(latchRequest && phase1){Phase1Write update;obsInc(4);}''')
# Reject non-page DMA extents and avoid evicting live mappings on TLB errors.
display_once('native_ufs_dpu_map(unsigned(pick),nullptr,0);slot.memory->complete();',
             '''if(!native_ufs_dpu_map(unsigned(pick),nullptr,0)) {
                native_legacy_direct[2]=native_legacy_direct[2]+1;
                if(tb_video::enabled()){tb_video::blocked=true;tb_video::reason(16384u);}
                return -1;
            }
            slot.memory->complete();''')
display_once('if(!pa || (pa&0xfff) || !length){ok=false;break;}',
             '''if(!pa || (pa&0xfff) || !length || (length&0xfff) ||
               length>mapMem->getLength()-offset || pa>=(1ull<<36) ||
               length>(1ull<<36)-pa || length/4096>8192-count){ok=false;break;}''')
display_once('        for(uint32_t y=0;y<args.height && uint64_t(y+1)*args.dstRowBytes<=outLen;++y)',
             '''        if(tb_video::enabled()) {
            tbHalfSnapshot(args.source,args.width,args.height,args.srcStride,out,outLen,args.dstRowBytes);
        } else for(uint32_t y=0;y<args.height && uint64_t(y+1)*args.dstRowBytes<=outLen;++y)''')
# Keep the optional backend's large FetchLayout out of flip()'s own stack
# frame. Use the original canScanout/present code without changing fallback.
flip_signature = '    void flip(uint32_t iova,uint32_t stride,const DirectSlot *slot=nullptr) {'
layout_begin = disp_txt.index('                    const auto fl=native_dpu::FetchLayout::fromLayers(&layer,1u);',
                              disp_txt.index(flip_signature))
layout_end = disp_txt.index('                    hasBackendLayout=false;', layout_begin)
layout_code = disp_txt[layout_begin:layout_end]
require(layout_code.count('return;') == 1 and 'ops->present(' in layout_code,
        'Unexpected legacy layer submission path')
display_once(layout_code, '                    if(tbFlipLayer(ops,layer))return;\n')
display_once(flip_signature,
             '    __attribute__((noinline)) bool tbFlipLayer(const NativeDpuBackendOps *ops,native_dpu::LayerDesc &layer) {\n'
             + layout_code.replace('return;', 'return true;') + '        return false;\n    }\n' + flip_signature)
display_src.write_text(disp_txt)
display_obj = OUT / 'NativeLegacyDisplay.o'
compile_cpp(display_src, display_obj, extra=('-I', str(OUT), '-I', str(KITS), '-I', str(DRIVERS / 'GopFramebuffer')))
raw = display_obj.read_bytes()
found = object_symbols(raw)
compiled = object_vtable(raw, found, '__ZTV19NativeLegacyDisplay', len(slots))
require(all(compiled), f'Exact owned {len(slots)}-entry vtable')
for i, (name, word) in enumerate(compiled):
    require(word >> 63 and word >> 48 & 1 and word >> 49 & 3 == 0 and (word >> 32) & 0xffff == slots[i][1],
            f'Slot {i} ({name}) signed with the original diversity {slots[i][1]:#x}')
family = (range(*(int(x, 16) for x in abi['family_text']))
          if 'family_text' in abi else range(0xfffffe000a27c000, 0xfffffe000a29a000))
bindings = {name: int(va, 16) + slide for name, va in abi['bindings'].items()}
owned, native = [], []
for i, (name, _) in enumerate(compiled):
    if name.startswith(('__ZN19NativeLegacyDisplay', '__ZNK19NativeLegacyDisplay')):
        owned.append(i)
    elif '25IOMobileFramebufferLegacy' in name:
        require(i not in pure, f'No unresolved original abstract target at slot {i}')
        require(bindings.get(name, slots[i][0] + slide) == slots[i][0] + slide, 'One original address per name')
        bindings[name] = slots[i][0] + slide
    else:
        require(i < BASE and slots[i][0] not in family, f'Slot {i} ({name}) is inherited unchanged by the original family')
        native.append(i)
require(pure <= set(owned), 'Every original abstract slot is implemented by the owned backend')
undefined = {n for n, _, k in found if k == 1 and 'IOMobileFramebufferLegacy' in n}
require(undefined <= set(bindings), 'Every original-class import is bound: ' + ', '.join(sorted(undefined - set(bindings))))
DATA = {'__ZN25IOMobileFramebufferLegacy10gMetaClassE', '__ZTV25IOMobileFramebufferLegacy'}
text, addresses = '.text\n.p2align 2\n', ''
for name, va in sorted(bindings.items()):
    if name in DATA:
        addresses += f'.globl {name}\n.set {name}, {va:#x}\n'
    else:
        addresses += f'.globl {name}.original\n.set {name}.original, {va:#x}\n'
        text += f'.globl {name}\n{name}:\n bti c\n b {name}.original\n'
disp_bind, disp_addr = compile_asm('original-bindings', OUT, text, addresses)
disp_late = late_object(display_obj, '__GLOBAL__sub_I_NativeLegacyDisplay.cpp', OUT / 'NativeLegacyDisplay.late.o')

support = OUT / 'LegacyDisplaySupport27.cpp'
support.write_text('''// SPDX-License-Identifier: BSD-2-Clause-Patent
// Generated by build-tb321fu-ipados27.py.
#include <IOKit/IOMemoryDescriptor.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSNumber.h>
#include "OriginalLegacyFramebufferABI.h"
// Use the same 24A446 offsets for the board's rejection report as for validateSwap.
extern "C" const unsigned native_legacy_request_layout[6] = {
    kRequestRect0, kRequestRect1, kRequestMasks, kRequestOptions, kRequestDims, kRequestSurfaces
};
extern "C" const unsigned tb321fu_display_queue_layout[2] = {kDisplayCurrent, kDisplayHead};
extern "C" IOMemoryDescriptor *native_legacy_surface_descriptor(OSObject *);
extern "C" OSObject *native_legacy_surface_create(OSObject *,void *,OSDictionary *);
extern "C" IOReturn native_legacy_surface_allocate(OSObject *);
extern "C" uint64_t native_legacy_surface_width(OSObject *),native_legacy_surface_height(OSObject *);
extern "C" uint64_t native_legacy_surface_stride(OSObject *);
extern "C" uint32_t native_legacy_surface_format(OSObject *),native_legacy_surface_planes(OSObject *);
extern "C" OSObject *native_legacy_default_surface_create(OSObject *root,uint32_t width,uint32_t height) {
    if(!root || !width || !height || width>16384 || height>16384)return nullptr;
    const uint64_t stride=(uint64_t(width)*4+127)&~uint64_t(127);
    const uint64_t bytes=(stride*height+4095)&~uint64_t(4095);
    OSDictionary *properties=OSDictionary::withCapacity(6);
    if(!properties)return nullptr;
    const char *keys[]={"IOSurfaceWidth","IOSurfaceHeight","IOSurfaceBytesPerRow",
                        "IOSurfaceBytesPerElement","IOSurfacePixelFormat","IOSurfaceAllocSize"};
    const uint64_t values[]={width,height,stride,4,0x42475241,bytes};
    bool valid=true;
    for(unsigned i=0;i<6 && valid;++i) {
        OSNumber *number=OSNumber::withNumber(values[i],64);
        valid=number && properties->setObject(keys[i],number);
        if(number)number->release();
    }
    OSObject *surface=valid?native_legacy_surface_create(root,nullptr,properties):nullptr;
    properties->release();
    if(!surface){printf("tb321fu-fb: default surface factory failed\\n");return nullptr;}
    IOReturn status=native_legacy_surface_allocate(surface);
    IOMemoryDescriptor *memory=native_legacy_surface_descriptor(surface);
    valid=status==kIOReturnSuccess && memory && memory->getLength()>=bytes &&
          native_legacy_surface_width(surface)==width && native_legacy_surface_height(surface)==height &&
          native_legacy_surface_stride(surface)==stride && native_legacy_surface_format(surface)==0x42475241 &&
          native_legacy_surface_planes(surface)==0;
    printf("tb321fu-fb: default surface %p status 0x%x valid %u %ux%u stride %llu bytes %llu\\n",
           surface,status,valid,width,height,stride,bytes);
    if(!valid){surface->release();return nullptr;}
    return surface;
}
extern "C" uint64_t native_legacy_surface_allocation(OSObject *surface) {
    IOMemoryDescriptor *memory=native_legacy_surface_descriptor(surface);return memory?memory->getLength():0;
}
extern "C" {char boot_progress_ext[8][48];}
extern "C" int boot_progress_prepare_scanout(void) {return 1;}
extern "C" void boot_progress_cancel_scanout(void) {}
extern "C" void boot_progress_stage(const char *) {}
extern "C" int boot_progress_pulse_anchor(uintptr_t,uint64_t,unsigned,unsigned,unsigned) {return 0;}
''')
support_obj = compile_cpp(support, OUT / 'LegacyDisplaySupport27.o', extra=('-Oz', '-I', str(OUT)))

full_audio_defs = (
    ('-DTB321FU_IPADOS27_FULL_AUDIO=1',)
    if os.environ.get('TB321FU_IPADOS27_FULL_AUDIO', '1') != '0'
    else ()
)
probe_src = KITS / 'Tb321fuLegacyDisplay27.cpp'
probe_obj = compile_cpp(probe_src, OUT / 'Tb321fuLegacyDisplay27.o',
                        extra=('-Oz', '-DTB321FU_IPADOS27=1', *full_audio_defs, '-I', str(OUT), '-I', str(DRIVERS / 'GopFramebuffer'), '-I', str(KITS)))
gop_obj = compile_cpp(DRIVERS / 'GopFramebuffer/NativeGOPPresenter.cpp', OUT / 'NativeGOPPresenter.o',
                      extra=('-Oz', '-I', str(DRIVERS / 'GopFramebuffer'), '-I', str(OUT)))
gop_late = late_object(gop_obj, '__GLOBAL__sub_I_NativeGOPPresenter.cpp', OUT / 'NativeGOPPresenter.late.o')

keystore_src = KITS / 'Tb321fuKeyStore.cpp'
keystore_obj = compile_cpp(keystore_src, OUT / 'Tb321fuKeyStore.o', extra=('-Oz', '-I', str(KITS)))
# Compile cold-path keybag state machine with -Os so KeybagEngine stack stays within frozen audit ceilings under XNU -O2.
aks_src = DRIVERS / 'AppleKeyStoreState/NativeKeyStoreEvents.cpp'
require(aks_src.is_file(), f'Missing {aks_src}')
aks_obj = compile_cpp(aks_src, OUT / 'NativeKeyStoreEvents.o', extra=('-Os',))
keyevents_late = late_object(aks_obj, '__GLOBAL__sub_I_NativeKeyStoreEvents.cpp', OUT / 'NativeKeyStoreEvents.late.o')

display_sources = [display_src, DRIVERS / 'GopFramebuffer/NativeGOPPresenter.cpp',
                   KITS / 'Tb321fuDisplayPerf27.h', KITS / 'Tb321fuHalfBlit.h', KITS / 'Tb321fuScanout.h',
                   KITS / 'Tb321fuFp16Display.inc', KITS / 'Tb321fuFp16Scanout.h', KITS / 'Tb321fuLatch27.h',
                   KITS / 'Tb321fuFp16Timing.h', KITS / 'Tb321fuRepeat25.h',
                   probe_src, keystore_src, DRIVERS / 'AppleKeyStoreState/NativeKeyStoreEvents.cpp',
                   support, display_path, OUT / 'OriginalLegacyFramebufferABI.h']
display_archive = OUT / 'libNativeLegacyDisplay.late.a'
display_archive.unlink(missing_ok=True)
run(['xcrun', 'ar', 'rcs', display_archive, disp_late, disp_bind, disp_addr, support_obj, probe_obj,
     gop_late, keystore_obj, keyevents_late])
print(f'PASS: built {display_archive} ({len(owned)} owned, {len(native)} native, {len(bindings)} bindings)')

# ---------------------------------------------------------------------------
# 2. NativeHidInput (public IOHIDFamily source API, hid-device-24A446.json, 207 slots)
# ---------------------------------------------------------------------------
hid_path, hid_abi = fixture('hid-device')
headers_report = json.loads((ROOT / 'build/tb321fu-source-storage/headers/headers.json').read_text())
hid_sdk = headers_report['sdk']
hid_include = ROOT / 'build/tb321fu-hid/include'
hid_root = (ROOT / 'refer/IOHIDFamily').resolve()
for source_dir, relative in ((hid_root / 'IOHIDFamily', 'IOKit/hid'),
                             (hid_root / 'IOHIDSystem/IOKit/hidsystem', 'IOKit/hidsystem')):
    dest = hid_include / relative
    dest.mkdir(parents=True, exist_ok=True)
    for hfile in sorted(source_dir.glob('*.h')):
        shutil.copyfile(hfile, dest / hfile.name)
tcond = ROOT / 'build/tb321fu-source-storage/headers/include/TargetConditionals.h'
if tcond.is_file():
    shutil.copyfile(tcond, hid_include / 'TargetConditionals.h')
sdk_kernel = Path(hid_sdk) / 'System/Library/Frameworks/Kernel.framework/Versions/A/Headers'
hid_extra = ['-Oz', '-DNATIVE_HID_SOURCE_API=1', '-DTB321FU_IPADOS27=1', '-I', str(hid_include), '-I', str(KITS),
             '-idirafter', str(sdk_kernel)]
hid_src = KITS / 'NativeHidInput.cpp'
hid_obj = compile_cpp(hid_src, HID_OUT / 'NativeHidInput.o', extra=tuple(hid_extra))
hid_raw = hid_obj.read_bytes()
hid_found = object_symbols(hid_raw)
hid_slots = [(int(t, 16), int(d, 16)) for t, d in hid_abi['slots']]
hid_pure_target = int(hid_abi['pure_target'], 16) if 'pure_target' in hid_abi else PURE_TARGET
hid_pure = {i for i, (t, _) in enumerate(hid_slots) if t == hid_pure_target}
hid_bindings = {n: int(v, 16) + slide for n, v in hid_abi['bindings'].items()}
hid_vtables = []
slot_of = {}
for vt_name in sorted({n for n, _, k in hid_found if n.startswith('__ZTV') and k != 1 and '9MetaClassE' not in n}):
    for i, entry in enumerate(object_vtable(hid_raw, hid_found, vt_name, len(hid_slots))):
        if entry and '11IOHIDDevice' in entry[0]:
            require(slot_of.setdefault(entry[0], i) == i, f'{entry[0]}: one slot in every owned vtable')
by_diversity = {}
for i, (_, d) in enumerate(hid_slots):
    by_diversity.setdefault(d, []).append(i)
for name in sorted({n for n, _, k in hid_found if k == 1 and '11IOHIDDevice' in n} - set(hid_bindings)):
    if name in slot_of:
        slot = slot_of[name]
    else:
        matches = by_diversity.get(discriminator(name[1:]), [])
        require(len(matches) == 1, f'{name}: one original IOHIDDevice slot with its discriminator')
        slot = matches[0]
    require(slot not in hid_pure, f'{name}: not an abstract original slot')
    hid_bindings[name] = hid_slots[slot][0] + slide
for vt_name in sorted({n for n, _, k in hid_found if n.startswith('__ZTV') and k != 1 and '9MetaClassE' not in n}):
    hid_entries = object_vtable(hid_raw, hid_found, vt_name, len(hid_slots))
    require(all(hid_entries), f'{vt_name}: at least the {len(hid_slots)} IOHIDDevice entries')
    for i, (name, word) in enumerate(hid_entries):
        require(word >> 63 and word >> 48 & 1 and word >> 49 & 3 == 0 and (word >> 32) & 0xffff == hid_slots[i][1],
                f'{vt_name} slot {i} ({name}) signed with the original diversity {hid_slots[i][1]:#x}')
        if '11IOHIDDevice' in name:
            require(hid_bindings.get(name) == hid_slots[i][0] + slide,
                    f'{vt_name} slot {i} ({name}) is the original entry')
    hid_vtables.append(vt_name)
hid_text, hid_addresses = '.text\n.p2align 2\n', ''
HID_DATA = {'__ZN11IOHIDDevice10gMetaClassE', '__ZTV11IOHIDDevice'}
for name, va in sorted(hid_bindings.items()):
    if name in HID_DATA:
        hid_addresses += f'.globl {name}\n.set {name}, {va:#x}\n'
    else:
        hid_addresses += f'.globl {name}.original\n.set {name}.original, {va:#x}\n'
        hid_text += f'.globl {name}\n{name}:\n bti c\n b {name}.original\n'
hid_bind, hid_addr = compile_asm('hid-bindings', HID_OUT, hid_text, hid_addresses)
hid_late = late_object(hid_obj, '__GLOBAL__sub_I_NativeHidInput.cpp', HID_OUT / 'NativeHidInput.late.o')
hid_probe_src = KITS / 'Tb321fuHidProbe27.cpp'
hid_probe = compile_cpp(hid_probe_src, HID_OUT / 'Tb321fuHidProbe27.o', extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))
hid_probe_late = late_object(hid_probe, '__GLOBAL__sub_I_Tb321fuHidProbe27.cpp', HID_OUT / 'Tb321fuHidProbe27.late.o')
print(f'PASS: HID: {len(hid_bindings)} original IOHIDDevice bindings, vtables {hid_vtables} match {len(hid_slots)} diversities')

# ---------------------------------------------------------------------------
# 3. TB321FU USB Device Controller (Tb321fuUsbMacos27, usb-xdci-24A446.json, 280 slots)
# ---------------------------------------------------------------------------
USB_OUT = ROOT / 'build/tb321fu-usb27'
USB_OUT.mkdir(parents=True, exist_ok=True)
xdci_path, xdci_abi = fixture('usb-xdci')
xhci_path, xhci_abi = fixture('usb-xhci')
require(len(xdci_abi['slots']) == 280 and int(xdci_abi['instance_size'], 16) == 0x2650,
        'usb-xdci-24A446.json must describe the 280-slot 0x2650 AppleUSBXDCI')
require(len(xhci_abi['slots']) == 323, 'usb-xhci-24A446.json must describe the 323-slot AppleUSBXHCI')
usb_slots = [(int(t, 16), int(d, 16)) for t, d in xdci_abi['slots']]
usb_methods = {int(k): v for k, v in xdci_abi['methods'].items()}
usb_base_slots = xdci_abi.get('base_slots', min(usb_methods))
usb_pure = {i for i, (t, _) in enumerate(usb_slots) if t == PURE_TARGET}
usb_names = ({int(k): v for k, v in xdci_abi['macros'].items()} if 'macros' in xdci_abi else
             {179: 'XDCI_KEEP_CONFIGURATIONS', 227: 'XDCI_DESIRED_POWER', 267: 'XDCI_TRANSPORT_ACTIVE',
              268: 'XDCI_POWER_ON', 269: 'XDCI_POWER_OFF', 270: 'XDCI_PARAMETERS',
              275: 'XDCI_CONTROLLER_RESET', 277: 'XDCI_PERIODIC_USAGE', 278: 'XDCI_PERIODIC_SET'})
usb_header = '// Generated from usb-xdci-24A446.json; opaque AppleUSBXDCI ABI only.\n#pragma once\n#include <IOKit/IOService.h>\n'
for slot, macro in usb_names.items():
    usb_header += f'#define {macro} {usb_methods[slot]["name"]}\n'
usb_header += f'''class AppleUSBXDCI : public IOService {{
 OSDeclareAbstractStructors(AppleUSBXDCI)
 unsigned char originalPrivate[{xdci_abi['instance_size']}-sizeof(IOService)];
public:
 void free() override;
 bool init(OSDictionary *properties=nullptr) override;
 IOReturn setProperties(OSObject *) override;
 bool start(IOService *) override;
 void stop(IOService *) override;
 bool terminate(IOOptionBits options=0) override;
 IOWorkLoop *getWorkLoop() const override;
 IOReturn callPlatformFunction(const OSSymbol *,bool,void *,void *,void *,void *) override;
 IOReturn setPowerState(unsigned long,IOService *) override;
 unsigned long maxCapabilityForDomainState(IOPMPowerFlags) override;
 unsigned long initialPowerStateForDomainState(IOPMPowerFlags) override;
 IOReturn powerStateWillChangeTo(IOPMPowerFlags,unsigned long,IOService *) override;
 IOReturn powerStateDidChangeTo(IOPMPowerFlags,unsigned long,IOService *) override;
'''
for i in range(usb_base_slots, len(usb_slots)):
    m = usb_methods[i]
    suffix = '=0' if i in usb_pure else ''
    usb_header += f' virtual {m["returns"]} {m["name"]}({m["parameters"]}){suffix};\n'
usb_header += f'}};\nstatic_assert(sizeof(AppleUSBXDCI)=={xdci_abi["instance_size"]},"Original AppleUSBXDCI instance size");\n'
(USB_OUT / 'OriginalUsbXdciABI.h').write_text(usb_header)

usb_src = KITS / 'Tb321fuUsbMacos27.cpp'
usb_obj = compile_cpp(usb_src, USB_OUT / 'Tb321fuUsbMacos27.o',
                      extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(USB_OUT), '-I', str(KITS)))
usb_raw = usb_obj.read_bytes()
usb_found = object_symbols(usb_raw)
usb_bindings = {n: int(v, 16) + slide for n, v in xdci_abi['bindings'].items()}
usb_vt = '__ZTV13Tb321fuXdci27'
usb_entries = object_vtable(usb_raw, usb_found, usb_vt, len(usb_slots))
require(all(usb_entries), f'{usb_vt}: at least {len(usb_slots)} AppleUSBXDCI entries')
for i, (name, word) in enumerate(usb_entries):
    require(word >> 63 and word >> 48 & 1 and word >> 49 & 3 == 0 and (word >> 32) & 0xffff == usb_slots[i][1],
            f'{usb_vt} slot {i} ({name}) signed with original diversity {usb_slots[i][1]:#x}')
    if '12AppleUSBXDCI' in name:
        require(i not in usb_pure, f'{usb_vt} slot {i} ({name}) implements an abstract original slot')
        require(usb_bindings.setdefault(name, usb_slots[i][0] + slide) == usb_slots[i][0] + slide, f'{name}: single address')
    elif not name.startswith(('__ZN13Tb321fuXdci27', '__ZNK13Tb321fuXdci27')):
        require(i < usb_base_slots, f'{usb_vt} slot {i} ({name}) inherited from IOService')
usb_slot_by_div = {d: i for i, (_, d) in enumerate(usb_slots)}
for name in sorted({n for n, _, k in usb_found if k == 1 and '12AppleUSBXDCI' in n} - set(usb_bindings)):
    slot = usb_slot_by_div.get(discriminator(name[1:]))
    require(slot is not None and slot not in usb_pure, f'{name}: original concrete AppleUSBXDCI slot')
    usb_bindings[name] = usb_slots[slot][0] + slide
usb_data = {'__ZN12AppleUSBXDCI10gMetaClassE', '__ZTV12AppleUSBXDCI'}
usb_text, usb_addresses = '.text\n.p2align 2\n', ''
for name, va in sorted(usb_bindings.items()):
    if name in usb_data:
        usb_addresses += f'.globl {name}\n.set {name}, {va:#x}\n'
    else:
        usb_addresses += f'.globl {name}.original\n.set {name}.original, {va:#x}\n'
        usb_text += f'.globl {name}\n{name}:\n bti c\n b {name}.original\n'
usb_bind, usb_addr = compile_asm('usb-bindings', USB_OUT, usb_text, usb_addresses)
usb_late = late_object(usb_obj, '__GLOBAL__sub_I_Tb321fuUsbMacos27.cpp', USB_OUT / 'Tb321fuUsbMacos27.late.o')
print(f'PASS: USB XDCI: {len(usb_bindings)} bindings, {usb_vt} matches {len(usb_slots)} PAC slots')

# ---------------------------------------------------------------------------
# 4. Board objects (watchdog, diag sysctl, touch, buttons, backlight, thermal/power)
# ---------------------------------------------------------------------------
gate1_src = KITS / 'Tb321fuGate1.cpp'
gate1_obj = compile_cpp(gate1_src, STAGE / 'Tb321fuGate1.o', extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))
progress_src = KITS / 'Tb321fuIpados27Progress.c'
progress_obj = compile_c(progress_src, STAGE / 'Tb321fuIpados27Progress.o', record=BSD_RECORD,
                         extra=('-Oz', '-mgeneral-regs-only', '-I', str(KITS)))
cpu_account_src = KITS / 'Tb321fuCpuAccounting27.c'
cpu_account_obj = compile_c(cpu_account_src, STAGE / 'Tb321fuCpuAccounting27.o',
                            extra=('-Oz', '-mgeneral-regs-only', '-I', str(KITS)))
# A semicolon in Darwin asm can silently eat everything after ISB or DSB.
# Check the emitted arm64 instructions, including the counter output register.
def instruction_pairs(obj, first, second):
    lines = run(['xcrun', 'otool', '-tvV', obj], text=True).lower().splitlines()
    ops = [' '.join(line.split()[1:]) for line in lines]
    return sum(a == first and second(b) for a, b in zip(ops, ops[1:]))

require(instruction_pairs(progress_obj, 'isb', lambda op: op.startswith('mrs ') and
                          op.endswith('cntpct_el0')) >= 3,
        'Progress requires physical counter reads at start, sample and panel measurement')
require(instruction_pairs(usb_obj, 'dsb sy', lambda op: op == 'isb'),
        'USB barrier lost instruction synchronization')
daily_power_src = KITS / 'Tb321fuDailyPower27.cpp'
daily_power_obj = compile_cpp(daily_power_src, STAGE / 'Tb321fuDailyPower27.o',
                              extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))
stubs_src = KITS / 'Tb321fuGate1Stubs.cpp'
stubs_obj = compile_cpp(stubs_src, STAGE / 'Tb321fuGate1Stubs.o', extra=('-Oz', '-I', str(KITS)))
diag_src = KITS / 'Tb321fuDiagSysctl.cpp'
vt_fixture = os.environ.get('TB321FU_IPADOS27_VT_FIXTURE', '0')
require(vt_fixture in ('0', '1', 'sequence'), 'Expected TB321FU_IPADOS27_VT_FIXTURE=0, 1 or sequence')
hevc_lab = os.environ.get('TB321FU_IPADOS27_HEVC_MAIN_LAB', '0')
require(hevc_lab in ('0', '1') and not (hevc_lab == '1' and vt_fixture != '0'),
        'Expected TB321FU_IPADOS27_HEVC_MAIN_LAB=0 or 1 without a VT fixture in lab mode')
fixture_flags = ('-DTB321FU_VT_FIXTURE=1',) if vt_fixture != '0' else ()
if vt_fixture == 'sequence':
    fixture_flags += ('-DTB321FU_VT_SEQUENCE=1',)
sync271 = os.environ.get('TB321FU_IPADOS27_VT_SYNC271', '0')
require(sync271 in ('0', '1') and (sync271 == '0' or hevc_lab == '1'),
        'VT synchronization counts require the HEVC Main lab without a pixel fixture')
sync271_flags = ('-DTB321FU_VT_SYNC271=1',) if sync271 == '1' else ()
format305 = os.environ.get('TB321FU_IPADOS27_VT_FORMAT305', '0')
require(format305 in ('0', '1') and (format305 == '0' or sync271 == '1'),
        'VT pixel format counts require synchronization counts in the HEVC Main lab')
format305_flags = ('-DTB321FU_VT_FORMAT305=1',) if format305 == '1' else ()
diag_obj = compile_cpp(
    diag_src,
    STAGE / 'Tb321fuDiagSysctl.o',
    extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS), f'-DTB321FU_BUILD_ID="{TB321FU_BUILD_ID}"',
           *fixture_flags, *sync271_flags, *format305_flags),
)

geni_spi_src = DRIVERS / 'QcomGeniSpi/GeniSpi.c'
geni_spi_obj = compile_c(geni_spi_src, STAGE / 'GeniSpi.o', record=BSD_RECORD, extra=('-Oz',))
nvt_proto_src = KITS / 'Tb321fuNvtProtocol.c'
nvt_proto_obj = compile_c(nvt_proto_src, STAGE / 'Tb321fuNvtProtocol.o', record=BSD_RECORD, extra=('-Oz',))
touch_src = KITS / 'Tb321fuTouchProbe.cpp'
touch_obj = compile_cpp(touch_src, STAGE / 'Tb321fuTouchProbe.o', extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))
buttons_src = KITS / 'Tb321fuButtons.cpp'
buttons_obj = compile_cpp(buttons_src, STAGE / 'Tb321fuButtons.o', extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))

NVT_FW_BIN = WORKSPACE / 'vendor_blobs/staged/novatek/novatek_ts_csot_fw.bin'
require(NVT_FW_BIN.is_file(), f'missing staged Novatek firmware at {NVT_FW_BIN}')
nvt_fw_size = NVT_FW_BIN.stat().st_size
nvt_fw_obj, _ = compile_asm(
    'NvtFirmware', STAGE,
    '.section __DATA,__data\n'
    '.balign 16\n'
    '.globl _tb321fu_touch_firmware, _tb321fu_touch_firmware_size\n'
    '_tb321fu_touch_firmware:\n'
    f'.incbin "{NVT_FW_BIN}"\n'
    '.balign 4\n'
    '_tb321fu_touch_firmware_size:\n'
    f'.long {nvt_fw_size}\n'
)

GENI_DIR = STAGE / 'geni'
GENI_DIR.mkdir(parents=True, exist_ok=True)
for name in ('GeniI2c.c', 'GeniI2c.h'):
    src_geni = WORKSPACE / 'refs/UniXNU-sheng/package' / name
    require(src_geni.is_file(), f'missing {src_geni}')
    shutil.copyfile(src_geni, GENI_DIR / name)
geni_obj = compile_c(GENI_DIR / 'GeniI2c.c', STAGE / 'GeniI2c.o', record=BSD_RECORD,
                     extra=('-Oz', '-I', str(GENI_DIR)))
bl_src = KITS / 'Tb321fuBacklight.cpp'
bl_obj = compile_cpp(bl_src, STAGE / 'Tb321fuBacklight.o',
                     extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS), '-I', str(GENI_DIR), '-I', str(DRIVERS / 'QcomGeniSpi')))

rpmh_vote_src = KITS / 'PadRpmhVote.cpp'
rpmh_vote_obj = compile_cpp(rpmh_vote_src, STAGE / 'PadRpmhVote.o',
                            extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS), '-I', str(SHENG_PACKAGE)))
thermal_src = KITS / 'PadThermal.cpp'
thermal_obj = compile_cpp(thermal_src, STAGE / 'PadThermal.o', extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))
thermal_lvl_src = KITS / 'Tb321fuThermalLevel.cpp'
thermal_lvl_raw = compile_cpp(thermal_lvl_src, STAGE / 'Tb321fuThermalLevel.o', extra=('-Oz', '-I', str(KITS)))
thermal_lvl_late = late_object(thermal_lvl_raw, '__GLOBAL__sub_I_Tb321fuThermalLevel.cpp',
                               STAGE / 'Tb321fuThermalLevel.late.o')
cpufreq_src = KITS / 'Tb321fuCpuFreq.cpp'
cpufreq_obj = compile_cpp(cpufreq_src, STAGE / 'Tb321fuCpuFreq.o',
                          extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))
dpu_pwr_src = KITS / 'Tb321fuDpuPower.cpp'
dpu_pwr_obj = compile_cpp(dpu_pwr_src, STAGE / 'Tb321fuDpuPower.o',
                          extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS), '-I', str(SHENG_PACKAGE)))
link_probe_src = KITS / 'Tb321fuDisplayRead.cpp'
link_probe_obj = compile_cpp(link_probe_src, STAGE / 'Tb321fuDisplayRead.o',
                             extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))
rtc_src = KITS / 'Tb321fuRtc.cpp'
rtc_obj = compile_cpp(rtc_src, STAGE / 'Tb321fuRtc.o', extra=('-Oz', '-I', str(KITS)))
pwr_idle_src = KITS / 'Tb321fuPowerIdle.cpp'
pwr_idle_obj = compile_cpp(pwr_idle_src, STAGE / 'Tb321fuPowerIdle.o',
                           extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS)))
dualc_src = KITS / 'Tb321fuDualC.cpp'
dualc_obj = compile_cpp(dualc_src, STAGE / 'Tb321fuDualC.o', extra=('-Oz', '-I', str(KITS)))
dp_disp_src = KITS / 'Tb321fuDpDisplay.cpp'
dp_disp_obj = compile_cpp(dp_disp_src, STAGE / 'Tb321fuDpDisplay.o', extra=('-Oz', '-I', str(KITS)))
dpu_pcc_src = KITS / 'Tb321fuDpuPcc.cpp'
dpu_pcc_obj = compile_cpp(dpu_pcc_src, STAGE / 'Tb321fuDpuPcc.o', extra=('-Oz', '-I', str(KITS)))
cam_probe_src = KITS / 'Tb321fuCamProbe.cpp'
cam_probe_obj = compile_cpp(cam_probe_src, STAGE / 'Tb321fuCamProbe.o', extra=('-Oz', '-I', str(KITS)))
ipados_stubs_src = KITS / 'Tb321fuIpados27Stubs.cpp'
ipados_stubs_obj = compile_cpp(ipados_stubs_src, STAGE / 'Tb321fuIpados27Stubs.o', extra=('-Oz', '-I', str(KITS)))

# ---------------------------------------------------------------------------
# 5. Hardware Video Decode (QcomIris VPU 3.3 + VtParavirt)
# ---------------------------------------------------------------------------
IRIS_WORK = DEVICE / '.cache/QcomIris-work'
IRIS_LINUX = IRIS_WORK / 'deps/linux/drivers/media/platform/qcom/iris'
from tb321fu_ipados27_iris_abi import LiveKit  # noqa: E402
iris_kit = LiveKit(WORKSPACE / 'refs/UniXNU')
gpu_provider = ROOT / 'build/adreno740/libAdreno740.a'
iris_abi_report = iris_kit.verify(gpu_provider)
ARM_SMMU_INC = iris_kit.include
IRIS_OUT = ROOT / 'build/tb321fu-iris33'
IRIS_OUT.mkdir(parents=True, exist_ok=True)
require((IRIS_WORK / 'kernel/VtParavirt.cpp').is_file() and (IRIS_LINUX / 'iris_vpu_buffer.c').is_file(),
        f'missing staged QcomIris-work at {IRIS_WORK}')

iris_c_inc = (
    '-Oz', '-Wno-error', '-mgeneral-regs-only',
    '-I', str(IRIS_WORK / 'include'),
    '-I', str(IRIS_WORK / 'src'),
    '-I', str(IRIS_WORK / 'shim'),
    '-I', str(IRIS_LINUX),
    '-I', str(ARM_SMMU_INC),
    '-I', str(SHENG_PACKAGE),
    '-I', str(KITS),
    '-I', str(KITS / 'iris33'),
)
iris_objects = []
for src in sorted((IRIS_WORK / 'src').glob('*.c')) + [
    IRIS_LINUX / 'iris_vpu_buffer.c',
    KITS / 'iris33/PadIrisClock.c',
    KITS / 'iris33/Sm8550AppsSmmu.c',
    SHENG_PACKAGE / 'QcomMdt.c',
]:
    if src.name == 'IrisMmu.c':
        with iris_kit.trace() as deps:
            iris_objects.append(compile_c(src, IRIS_OUT / 'IrisMmu.o', record=C_RECORD,
                                          extra=(*iris_c_inc, *deps)))
    else:
        iris_objects.append(compile_c(src, IRIS_OUT / f'{src.stem}.o', record=C_RECORD, extra=iris_c_inc))
iris_objects.append(compile_c(
    KITS / 'PadIrisFirmware.c', IRIS_OUT / 'PadIrisFirmware.o', record=BSD_RECORD,
    extra=('-Oz', '-I', str(KITS), '-I', str(SHENG_PACKAGE))))

iris_cpp_inc = (
    '-Oz', '-Wno-error',
    '-I', str(IRIS_WORK / 'include'),
    '-I', str(IRIS_WORK / 'kernel'),
    '-I', str(IRIS_WORK / 'shim'),
    '-I', str(IRIS_LINUX),
    '-I', str(KITS),
    '-I', str(KITS / 'iris33'),
    '-I', str(SHENG_PACKAGE),
    '-I', str(ARM_SMMU_INC),
)
# Collect diagnostic counts in the staged sources only.
def iris_replace(text, anchor, replacement, expected=1):
    require(text.count(anchor) == expected, f'Unexpected Iris33 anchor count: {anchor[:72]}')
    return text.replace(anchor, replacement)


iris_media_in = IRIS_WORK / 'kernel/IrisMedia.cpp'
iris_probe_in = KITS / 'Tb321fuIrisVideoProbe.cpp'
iris_media_src = IRIS_OUT / iris_media_in.name
iris_probe_src = IRIS_OUT / iris_probe_in.name
iris_text = iris_media_in.read_text()
for iris_index, iris_field, iris_sites in ((9, 'InputQueued', 1), (10, 'OutputQueued', 4)):
    iris_anchor = f'iris_media_stats[{iris_index}] = iris_media_stats[{iris_index}] + 1;'
    iris_text = iris_replace(iris_text, iris_anchor,
                            iris_anchor + f' tb_iris27::add(m->encoder, tb_iris27::{iris_field});', iris_sites)
iris_anchor = 'if (f->error) iris_media_stats[12] = iris_media_stats[12] + 1;'
iris_text = iris_replace(iris_text, iris_anchor, iris_anchor +
                         '\n    tb_iris27::done(m->encoder, f->data_size, f->error, f->last);')
iris_anchor = '\nvolatile uint32_t iris_media_stats[14];'
iris_text = iris_replace(iris_text, iris_anchor, iris_anchor + '\n#include "Tb321fuIrisStats27.inc"')

iris_probe_text = iris_probe_in.read_text()
iris_anchor = 'extern "C" void tb321fu_iris33_start(void)\n{'
iris_probe_text = iris_replace(iris_probe_text, iris_anchor,
                              'extern "C" void tb321fu_ipados27_iris_begin(unsigned, unsigned);\n' + iris_anchor)
iris_anchor = 'if (!__atomic_compare_exchange_n(&startPhase, &idle, 1u, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return;'
iris_probe_text = iris_replace(iris_probe_text, iris_anchor, iris_anchor + '''
    unsigned trace = 0, seconds = 0;
    PE_parse_boot_argn("tb-g2", &trace, sizeof trace);
    PE_parse_boot_argn("autoreset", &seconds, sizeof seconds);
    tb321fu_ipados27_iris_begin(trace, seconds);''')
if fixture_flags:
    iris_probe_text = iris_replace(iris_probe_text, iris_anchor, iris_anchor + '\n    tb321fu_vt_fixture_arm();')
    iris_probe_text = iris_replace(iris_probe_text, 'extern "C" void tb321fu_ipados27_iris_begin(',
                                  '#include "Tb321fuVtFixtureGate.inc"\nextern "C" void tb321fu_ipados27_iris_begin(')
    # Carry the actual offset so the comparison can reject nonzero values.
    iris_text = iris_replace(iris_text, 'uint32_t bytesused, uint32_t flags, uint64_t timestamp) {',
                             'uint32_t bytesused, uint32_t flags, uint64_t timestamp, uint32_t offset = 0) {')
    iris_text = iris_replace(iris_text, 'b.plane.bytesused = bytesused;',
                             'b.plane.data_offset = offset; b.plane.bytesused = bytesused;')
    iris_text = iris_replace(iris_text, 'slot, f->data_size, flags, f->timestamp);',
                             'slot, f->data_size, flags, f->timestamp, f->data_offset);')
iris_media_src.write_text(iris_text)
iris_probe_src.write_text(iris_probe_text)

# Work on a fresh copy so the iPadOS AV1 fix cannot change other targets.
sync271_sources = []
if sync271_flags:
    from tb321fu_ipados27_vtsync import stage_host, stage_media
    sync271_sources = [ROOT / 'scripts/tb321fu_ipados27_vtsync.py',
                       KITS / 'iris33/Tb321fuVtSync271.h', KITS / 'iris33/Tb321fuVtSync271.inc']
hevc_lab_sources = []
iris_vt_patch = KITS / 'iris33/Tb321fuAv1Order.patch'
iris_delivery_patch = KITS / 'iris33/Tb321fuVtDelivery.patch'
iris_vt_src = IRIS_OUT / 'VtHost.cpp'
iris_vt_src.write_bytes((IRIS_WORK / 'kernel/VtHost.cpp').read_bytes())
run(['patch', '-s', '-F', '0', '-f', '-i', iris_vt_patch, iris_vt_src])
run(['patch', '-s', '-F', '0', '-f', '-i', iris_delivery_patch, iris_vt_src])

vt_fixture_sources = []
if fixture_flags:
    fixture_patch = KITS / 'iris33/Tb321fuVtFixture.patch'
    fixture_gen = ROOT / 'scripts/tb321fu_ipados27_vtfixture.py'
    fixture_header = IRIS_OUT / 'Tb321fuVtFixtureData.h'
    run([sys.executable, '-B', fixture_gen, '--output', fixture_header,
         *(['--sequence'] if vt_fixture == 'sequence' else [])])
    run(['patch', '-s', '-F', '0', '-f', '-i', fixture_patch, iris_vt_src])
    iris_cpp_inc += ('-I', str(IRIS_OUT), *fixture_flags)
    vt_fixture_sources = [fixture_gen, fixture_header, fixture_patch, KITS / 'iris33/Tb321fuVtFixture.inc',
                          KITS / 'iris33/Tb321fuVtFixtureGate.inc', ROOT / 'patches/video/Tb321fuVideoClips.json']

for src in (
    iris_probe_src,
    iris_media_src,
    iris_vt_src,
    IRIS_WORK / 'kernel/VtParavirt.cpp',
):
    # Ordinary staging and the existing fixture are independent of this experiment.
    if src == iris_vt_src and hevc_lab == '1':
        lab_patch = KITS / 'iris33/Tb321fuHevcMain143.patch'
        lab_gate = KITS / 'iris33/Tb321fuHevcMain143.inc'
        run(['patch', '-s', '-F', '0', '-f', '-i', lab_patch, iris_vt_src])
        list_anchor = 'void decoderList(Client *c, const Header &h) {'
        iris_vt_src.write_text(iris_replace(iris_vt_src.read_text(), list_anchor,
                               '#include "Tb321fuHevcMain143.inc"\n\n' + list_anchor))
        hevc_lab_sources = [lab_patch, lab_gate]
    extra = iris_cpp_inc
    if sync271_flags and src in (iris_media_src, iris_vt_src):
        stage_sync = stage_media if src == iris_media_src else stage_host
        src.write_text(stage_sync(src.read_text()))
        extra += sync271_flags
        if format305_flags and src == iris_vt_src:
            # This patch uses the staged Pool and Sent sites, after the lab and sync changes.
            format_patch = KITS / 'iris33/Tb321fuVtFormat305.patch'
            run(['patch', '-s', '-F', '0', '-f', '-i', format_patch, src])
            sync271_sources.append(format_patch)
            extra += format305_flags
    obj = compile_cpp(src, IRIS_OUT / f'{src.stem}.o', extra=extra)
    if src.name == 'VtParavirt.cpp':
        obj = late_object(obj, '__GLOBAL__sub_I_VtParavirt.cpp', IRIS_OUT / 'VtParavirt.late.o')
    iris_objects.append(obj)
print(f'PASS: Iris33 VPU: {len(iris_objects)} objects compiled')

# ---------------------------------------------------------------------------
# 6. Wi-Fi (Ath12kWifi WCN7850 + iOS WifiNet with SHENG_WIFI_ETHERNET=0)
# ---------------------------------------------------------------------------
WIFI_OUT = ROOT / 'build/tb321fu-wifi'
WIFI_OUT.mkdir(parents=True, exist_ok=True)
ATH12K_OBJ_DIR = DEVICE / '.cache/tb321fu-ath12k-build/objects'
ath12k_objs = sorted(ATH12K_OBJ_DIR.glob('*.o'))
require(len(ath12k_objs) > 10, f'missing staged Ath12kWifi objects in {ATH12K_OBJ_DIR}')

LEGACY_SHENG_PKG = WORKSPACE / 'refs/UniXNU-sheng/package'
def _patch_wifi(name):
    return subprocess.check_output(
        ['patch', '--silent', '--batch', '--fuzz=0', '--output=-',
         str(LEGACY_SHENG_PKG / name), str((DEVICE / 'patches/wifi' / (Path(name).stem + '.patch')) if (DEVICE / 'patches/wifi' / (Path(name).stem + '.patch')).is_file() else (CAIHONG_ROOT / 'patches/wifi' / (Path(name).stem + '.patch')))],
        text=True, env=CLEAN_ENV)

wp_src = (LEGACY_SHENG_PKG / 'WifiProbe.cpp').read_text()
def _wp_part(first, end):
    require(wp_src.count(first) == 1 and wp_src.count(end) == 1, f'WifiProbe section {first}')
    return wp_src[wp_src.index(first):wp_src.index(end, wp_src.index(first))]

wp_arena = _wp_part('constexpr unsigned kArenaBlocks', '// Each line carries')
wp_arena = wp_arena.replace('if (&native_ufs_extra_va == nullptr || !native_ufs_extra_va', 'if (!native_ufs_extra_va')
wp_arena = wp_arena.replace('    n = (n + 63)', '    if (!n || n > gArena.bytes) return nullptr;\n    n = (n + 63)')
wp_alloc = _wp_part('void pHalt() {', '// Data-backed firmware files')
wp_alloc = wp_alloc.replace('uint64_t pDmaMap(void *p, size_t, int)', 'uint64_t pDmaMap(void *p, size_t n, int)')
wp_alloc = wp_alloc.replace('return gArena.iova + ((uint8_t *)p - gArena.va);',
                            'const size_t offset=(uint8_t *)p-gArena.va;\n'
                            '    return n <= gArena.bytes-offset ? gArena.iova+offset : 0;')
wp_alloc = wp_alloc.replace('void pDmaSync(uint64_t, size_t, int) {}',
                            'void pDmaSync(uint64_t, size_t, int) { __asm__ volatile("dsb sy" ::: "memory"); }')
wp_fw = _wp_part('struct FwCache {', '// Configuration space of the endpoint')
wp_cfg = _wp_part('uint32_t gPcieCap, gMsiCap;', '// The network side (WifiNet.cpp)')
wp_cfg = wp_cfg.replace('    const uint32_t w = gCfg[(o & ~3u) / 4];',
                        '    if ((size != 1 && size != 2 && size != 4) || o > 4096u-size || (o & (size-1))) return -1;\n'
                        '    const uint32_t w = gCfg[(o & ~3u) / 4];')
wp_cfg = wp_cfg.replace('    if (size == 4)',
                        '    if ((size != 1 && size != 2 && size != 4) || o > 4096u-size || (o & (size-1))) return -1;\n    if (size == 4)')
wp_ctrl = _wp_part('struct ControlClient {', 'void wifiStack(volatile')
(WIFI_OUT / 'PadAth12kCallbacks.inc').write_text(wp_arena + wp_alloc + wp_fw + wp_cfg + wp_ctrl)

wifi_fw_src = WIFI_OUT / 'WifiFirmware.c'
wifi_fw_src.write_text(_patch_wifi('WifiFirmware.c'))
wifi_scan_text = (LEGACY_SHENG_PKG / 'WifiScan.h').read_text()
require('#define SHENG_WIFI_SCAN_FREQUENCIES 64u' in wifi_scan_text,
        'Missing SHENG_WIFI_SCAN_FREQUENCIES 64u anchor in WifiScan.h')
wifi_scan_text = wifi_scan_text.replace(
    '#define SHENG_WIFI_SCAN_FREQUENCIES 64u',
    '#include "nw_abi.h"\n#define SHENG_WIFI_SCAN_FREQUENCIES NW_WIFI_SCAN_FREQUENCIES_MAX',
    1,
)
(WIFI_OUT / 'WifiScan.h').write_text(wifi_scan_text)

wifi_net_text = (LEGACY_SHENG_PKG / 'WifiNet.cpp').read_text()
require('static_assert(SHENG_WIFI_SCAN_FREQUENCIES == NW_WIFI_SCAN_FREQUENCIES_MAX' in wifi_net_text,
        'Missing SHENG_WIFI_SCAN_FREQUENCIES == NW_WIFI_SCAN_FREQUENCIES_MAX static_assert in WifiNet.cpp')
_f1 = wifi_net_text.index("    // Where the interface's input thread stands")
_e1 = wifi_net_text.index('\n  }', _f1)
wifi_net_text = wifi_net_text[:_f1] + wifi_net_text[_e1:]
_f2 = wifi_net_text.index('  if (stalled > 3) return;')
_e2 = wifi_net_text.index('\n}', _f2)
wifi_net_text = wifi_net_text[:_f2] + wifi_net_text[_e2:]
wifi_net_text = wifi_net_text.replace(', on_rx_packet_ex };', ' };')
wifi_net_text = wifi_net_text.replace(
    'nw_wifi_tx_packet_ex(m, length, mbuf_read, mbuf_release, csumFlags, &wakeNeeded)',
    '(wakeNeeded = 1, nw_wifi_tx_packet(m, length, mbuf_read, mbuf_release))')
wifi_net_compat = (
    '#include <stdint.h>\n'
    '#ifndef NW_CSUM_RX_VALID\n'
    '#define NW_CSUM_RX_VALID 1u\n'
    '#define NW_CSUM_TX_TCP4  1u\n'
    '#define NW_CSUM_TX_UDP4  2u\n'
    '#define NW_CSUM_TX_TCP6  4u\n'
    '#define NW_CSUM_TX_UDP6  8u\n'
    '#endif\n'
    'extern "C" int nw_wifi_teardown_pending(void);\n'
    'enum { kBssidChangeLinkDown = 2, kBssidChangeLinkUpJoin = 3 };\n'
    'struct bssid_changed_event { uint32_t reserved[6]; uint32_t reason; };\n'
    'static_assert(sizeof(bssid_changed_event) == 28, "27.x APPLE80211_M_BSSID_CHANGED");\n'
)
# 27.x CoreWiFi / wifid join & scan compatibility (matching refs-ipados27/UniXNU-sheng/package/WifiNet.cpp):
#   1) 28-byte APPLE80211_M_BSSID_CHANGED event with reason at +0x18 (2 = LINK_DOWN, 3 = LINK_UP_JOIN)
#      plus gAir / gLastPsScanMs reset on link-down and kScanCacheClear.
#   2) Accept Apple80211 kPowerSave modes 0..7 instead of rejecting 3..7 with EINVAL.
#   3) Full 2.4 GHz (ch 1..13) + 5 GHz UNII-1/2A/2C/3 supported channel list (38 channels > 32 ->
#      WifiScan.h sheng_wifi_scan_frequencies() returns 0 for full-band 2.4+5 GHz firmware scan).
require(wifi_net_text.count('  post_event(kEvSsidChanged, nullptr, 0); post_event(kEvBssidChanged, nullptr, 0);') == 2,
        'Unexpected kEvBssidChanged post_event anchor count in WifiNet.cpp')
wifi_net_text = wifi_net_text.replace(
    '  link_event ev{}; ev.down = 1; ev.involuntary = involuntary; ev.reason = static_cast<uint32_t>(reason);\n'
    '  post_event(kEvLinkChanged, &ev, sizeof ev);\n'
    '  post_event(kEvSsidChanged, nullptr, 0); post_event(kEvBssidChanged, nullptr, 0);',
    '  memset(&gAir, 0, sizeof gAir);\n'
    '  gLastPsScanMs = 0;\n'
    '  link_event ev{}; ev.down = 1; ev.involuntary = involuntary; ev.reason = static_cast<uint32_t>(reason);\n'
    '  post_event(kEvLinkChanged, &ev, sizeof ev);\n'
    '  bssid_changed_event bev{}; bev.reason = kBssidChangeLinkDown;\n'
    '  post_event(kEvSsidChanged, nullptr, 0); post_event(kEvBssidChanged, &bev, sizeof bev);',
    1,
)
wifi_net_text = wifi_net_text.replace(
    '  if (result == NW_RES_OK) {\n'
    '    post_event(kEvSsidChanged, nullptr, 0); post_event(kEvBssidChanged, nullptr, 0);',
    '  if (result == NW_RES_OK) {\n'
    '    bssid_changed_event bev{}; bev.reason = kBssidChangeLinkUpJoin;\n'
    '    post_event(kEvSsidChanged, nullptr, 0); post_event(kEvBssidChanged, &bev, sizeof bev);',
    1,
)
require('      if (mode > 2u) return EINVAL;' in wifi_net_text, 'Missing kPowerSave mode cap anchor in WifiNet.cpp')
wifi_net_text = wifi_net_text.replace('      if (mode > 2u) return EINVAL;', '      if (mode > 7u) return EINVAL;', 1)
require('    case kScanCacheClear: case kLocale: case kCountryCode: case kAuthType: case kCipherKey: return 0;' in wifi_net_text,
        'Missing kScanCacheClear anchor in WifiNet.cpp')
wifi_net_text = wifi_net_text.replace(
    '    case kScanCacheClear: case kLocale: case kCountryCode: case kAuthType: case kCipherKey: return 0;',
    '    case kScanCacheClear: memset(&gAir, 0, sizeof gAir); gLastPsScanMs = 0; return 0;\n'
    '    case kLocale: case kCountryCode: case kAuthType: case kCipherKey: return 0;',
    1,
)
require('    static const uint16_t known[] = { 2412, 2417, 2422, 2427, 2432, 2437, 2442, 2447, 2452, 2457, 2462, 5180, 5200, 5220, 5240, 5745, 5765, 5785, 5805, 5825 };' in wifi_net_text,
        'Missing kSupportedChannels known[] anchor in WifiNet.cpp')
wifi_net_text = wifi_net_text.replace(
    '    static const uint16_t known[] = { 2412, 2417, 2422, 2427, 2432, 2437, 2442, 2447, 2452, 2457, 2462, 5180, 5200, 5220, 5240, 5745, 5765, 5785, 5805, 5825 };',
    '    static const uint16_t known[] = { 2412, 2417, 2422, 2427, 2432, 2437, 2442, 2447, 2452, 2457, 2462, 2467, 2472, '
    '5180, 5200, 5220, 5240, 5260, 5280, 5300, 5320, '
    '5500, 5520, 5540, 5560, 5580, 5600, 5620, 5640, 5660, 5680, 5700, 5720, '
    '5745, 5765, 5785, 5805, 5825 };',
    1,
)
from tb321fu_ipados27_wifi import patch_scan  # noqa: E402
wifi_net_text = patch_scan(wifi_net_text)
wifi_net_src = WIFI_OUT / 'WifiNet.cpp'
wifi_net_src.write_text(wifi_net_compat + wifi_net_text + '''
extern "C" bool tb321fu_ipados27_en0(void) {
    ifnet_t iface = __atomic_load_n(&gIf, __ATOMIC_ACQUIRE);
    return iface && ifnet_unit(iface) == 0 && ifnet_name(iface) && !strcmp(ifnet_name(iface), "en");
}
// A single undirected scan via the same boundary used by the Settings UI.
// Respect radio power, an existing scan, and any association in progress.
extern "C" int tb321fu_ipados27_scan_once(void) {
    if (!gPower || !tb321fu_ipados27_en0() || __atomic_load_n(&gScanning, __ATOMIC_ACQUIRE))
        return 1;
    nw_wifi_status status{};
    nw_wifi_status_get(&status);
    if (status.state != NW_STA_IDLE || nw_wifi_teardown_pending()) return 2;
    int result = nw_wifi_scan(nullptr, 0);
    if (!result) sheng_wifi_wake();
    return result;
}
''')

macsdk = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--show-sdk-path'],
                                 text=True, env=CLEAN_ENV).strip()
wifi_fw_obj = compile_c(wifi_fw_src, WIFI_OUT / 'WifiFirmware.o', record=BSD_RECORD,
                        extra=('-Os', '-Wno-error', '-I', str(LEGACY_SHENG_PKG)))
wifi_net_obj = compile_cpp(wifi_net_src, WIFI_OUT / 'WifiNet.o', extra=(
    '-Os', '-Wno-error',
    '-I', str(WIFI_OUT), '-I', str(LEGACY_SHENG_PKG),
    '-I', str(ATH12K_ROOT / 'include'), '-I', str(ATH12K_ROOT / 'shim/include'),
    '-idirafter', f'{macsdk}/System/Library/Frameworks/Kernel.framework/Headers'))
wifi_pwr_obj = compile_cpp(KITS / 'Tb321fuWifiPower.cpp', WIFI_OUT / 'Tb321fuWifiPower.o',
                           extra=('-Os', '-I', str(KITS), '-I', str(LEGACY_SHENG_PKG)))
wifi_rt_obj = compile_cpp(KITS / 'Tb321fuWifiRuntime.cpp', WIFI_OUT / 'Tb321fuWifiRuntime.o', extra=(
    '-Os', '-Wno-error', '-DTB321FU_IPADOS27=1',
    '-I', str(WIFI_OUT), '-I', str(KITS), '-I', str(LEGACY_SHENG_PKG),
    '-I', str(ATH12K_ROOT / 'include'), '-I', str(ATH12K_ROOT / 'shim/include')))
wifi_objects = [wifi_fw_obj, wifi_net_obj, wifi_pwr_obj, wifi_rt_obj] + ath12k_objs
print(f'PASS: Wi-Fi: {len(wifi_objects)} objects ({len(ath12k_objs)} ath12k + 4 glue)')

# ---------------------------------------------------------------------------
# 7. Bluetooth (QcaBluetooth WCN7850 + UART.SK H4)
# ---------------------------------------------------------------------------
BT_WORK = DEVICE / '.cache/QcaBluetooth-work'
BT_OUT = ROOT / 'build/tb321fu-bt'
BT_OUT.mkdir(parents=True, exist_ok=True)
require((BT_WORK / 'src/qbt_transport.c').is_file() and (BT_WORK / 'out/linux/btqca.c').is_file(),
        f'missing staged QcaBluetooth-work at {BT_WORK}')


def stage_bt_transport(source):
    """Observe committed UART.SK bytes under bt_sk_lock, leaving the cached provider untouched."""
    def edit(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f'QcaBluetooth transport anchor changed: {old!r}')
        source = source.replace(old, new)

    edit('#define BT_SK_FIFO 8192u', '''#define BT_SK_FIFO 8192u
extern void tb321fu_bt_slot_rx(const uint8_t *, uint32_t, uint32_t, uint32_t);
extern void tb321fu_bt_slot_progress(uint32_t, uint32_t);
extern bool tb321fu_bt_slot_current(void);
extern void tb321fu_bt_slot_drop(uint32_t);''')
    # A channel can outlive its control socket. Old sync callbacks must never take
    # bytes from a new session or put stale commands into its TX queue.
    for owner in ('txring', 'rxring'):
        prefix = 'errno_t ' if owner == 'rxring' else '    '
        edit(prefix + 'error=bt_sk_io_status();',
             prefix + f'error=(ring==bt_sk.{owner})?bt_sk_io_status():ENOTCONN;')
    edit('bt_sk.rx_dropped+=n;', 'tb321fu_bt_slot_drop(n);bt_sk.rx_dropped+=n;')
    # Recheck the worker's session under the FIFO lock. On a rapid reopen,
    # leave the new client's commands untouched and defer the stale RX tail
    # to the normal qbt_set_service(false) cancellation on the next tick.
    edit('    if(n>BT_SK_FIFO-bt_sk.rx_len) n=BT_SK_FIFO-bt_sk.rx_len;',
         '''    if(!tb321fu_bt_slot_current()) {lck_mtx_unlock(&bt_sk_lock);return 0;}
    if(n>BT_SK_FIFO-bt_sk.rx_len) n=BT_SK_FIFO-bt_sk.rx_len;''')
    edit('    uint32_t n=bt_sk.tx_len<max?bt_sk.tx_len:max;',
         '''    if(!bt_sk.connected || bt_sk.closing || bt_sk.boot || !bt_sk.txring ||
       !bt_sk.rxring || !tb321fu_bt_slot_current()) {lck_mtx_unlock(&bt_sk_lock);return 0;}
    uint32_t n=bt_sk.tx_len<max?bt_sk.tx_len:max;''')
    edit('    (void)kern_channel_reclaim(ring);',
         '''    const uint32_t start=bt_sk.rx_head,available=bt_sk.rx_len;
    const uint32_t reclaimed=kern_channel_reclaim(ring);
    uint32_t advanced=0;''')
    edit('bt_sk.rx_head=head;bt_sk.rx_len=length;',
         'bt_sk.rx_head=head;bt_sk.rx_len=length;++advanced;')
    edit('kern_channel_advance_slot(ring,prev);++bt_sk_kicks_rx;}',
         '''kern_channel_advance_slot(ring,prev);++bt_sk_kicks_rx;
        tb321fu_bt_slot_rx(bt_sk.rx,BT_SK_FIFO,start,available-bt_sk.rx_len);}
    if(reclaimed || advanced) tb321fu_bt_slot_progress(reclaimed,advanced);''')
    clear = 'bt_sk.rx_head=bt_sk.rx_len=bt_sk.tx_head=bt_sk.tx_len=0;'
    edit('    ' + clear, '    tb321fu_bt_slot_drop(bt_sk.rx_len);' + clear)
    edit('if(!enabled || error)' + clear,
         'if(!enabled || error){tb321fu_bt_slot_drop(bt_sk.rx_len);' + clear + '}')
    return source


def stage_bt_commit_timing(source):
    """Only lengths under bt_sk_lock. Never inspect slots or alter notification order."""
    def edit(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f'QcaBluetooth timing anchor changed: {old!r}')
        source = source.replace(old, new)

    decl = 'extern bool tb321fu_bt_slot_current(void);'
    edit(decl, decl + '''
extern void tb321fu_bt_tx_batch(bool);
extern void tb321fu_bt_tx_taken(void);''')
    check = '    error=(ring==bt_sk.txring)?bt_sk_io_status():ENOTCONN;'
    edit(check, check + '\n    const uint32_t before=bt_sk.tx_len;')
    done = '    if(prev) ++bt_sk_kicks_tx;'
    unlock = '\n    lck_mtx_unlock(&bt_sk_lock);'
    edit(done + unlock, done + '\n    if(bt_sk.tx_len>before) tb321fu_bt_tx_batch(before==0);' + unlock)
    take = '    bt_sk_fifo_get(bt_sk.tx,&bt_sk.tx_head,&bt_sk.tx_len,data,n);'
    notify = '\n    if(n && bt_sk.txring && !bt_sk.closing) bt_sk_notify(bt_sk.txring);'
    edit(take + notify, take + '\n    if(n) tb321fu_bt_tx_taken();' + notify)
    return source


(BT_OUT / 'qbt_transport.c').write_text(
    stage_bt_commit_timing(stage_bt_transport((BT_WORK / 'src/qbt_transport.c').read_text())))
bt_c_inc = (
    '-Os', '-Wno-error', '-Wno-sign-compare',
    '-I', str(BT_WORK / 'include'),
    '-I', str(BT_WORK / 'src'),
    '-I', str(BT_WORK / 'shim'),
    '-I', str(BT_WORK / 'out/linux'),
)
bt_objects = [
    compile_c(BT_WORK / 'src/qbt_core.c', BT_OUT / 'qbt_core.o', record=BSD_RECORD, extra=bt_c_inc),
    compile_c(BT_WORK / 'src/qbt_linux.c', BT_OUT / 'qbt_linux.o', record=BSD_RECORD, extra=bt_c_inc),
    compile_c(BT_OUT / 'qbt_transport.c', BT_OUT / 'qbt_transport.o', record=BSD_RECORD, extra=bt_c_inc),
    compile_c(BT_WORK / 'out/linux/btqca.c', BT_OUT / 'btqca.o', record=BSD_RECORD, extra=bt_c_inc),
    compile_cpp(KITS / 'Tb321fuBluetooth.cpp', BT_OUT / 'Tb321fuBluetooth.o',
                extra=('-Os', '-Wno-error', '-DTB321FU_IPADOS27=1', '-I', str(KITS), '-I', str(BT_WORK / 'include'), '-I', str(BT_WORK / 'src'))),
]
print(f'PASS: Bluetooth: {len(bt_objects)} objects compiled')

# ---------------------------------------------------------------------------
# 8. ADSP + FastRPC + Sensors + Audio (2xAW88461 + AudioReach) + Battery
# ---------------------------------------------------------------------------
ADSP_OUT = ROOT / 'build/tb321fu-adsp-audio'
ADSP_OUT.mkdir(parents=True, exist_ok=True)
SENSOR_REG_DIR = DEVICE / '.cache/tb321fu-sensor-reg'
SENSOR_REG_H = SENSOR_REG_DIR / 'Tb321fuSensorsRegistryData.h'
stage_sensor_script = DEVICE / 'scripts/stage-tb321fu-sensor-reg.py'
if stage_sensor_script.is_file():
    run([sys.executable, str(stage_sensor_script), '--out', str(SENSOR_REG_H)])
require(SENSOR_REG_H.is_file(), f'missing staged sensor registry header at {SENSOR_REG_H}')

fw_reader_obj = compile_c(KITS / 'Tb321fuFwReader.c', ADSP_OUT / 'Tb321fuFwReader.o',
                          record=BSD_RECORD, extra=('-Oz',))
adsp_c_inc = ('-Oz', '-Wno-error', '-I', str(LEGACY_SHENG_PKG), '-I', str(KITS), '-I', str(CAIHONG_ROOT / 'package'))
adsp_c_objs = [
    compile_c(LEGACY_SHENG_PKG / name, ADSP_OUT / f'{Path(name).stem}.o', record=C_RECORD, extra=adsp_c_inc)
    for name in ('QcomQmp.c', 'QcomGlink.c', 'QcomSmem.c', 'QcomSmp2p.c', 'ShengGpr.c')
]
pad_ar_c = ADSP_OUT / 'PadAudioReach.c'
pad_ar_c.write_text(
    ((KITS / 'PadAudioReach.c') if (KITS / 'PadAudioReach.c').is_file() else (CAIHONG_ROOT / 'package/PadAudioReach.c')).read_text().replace(
        '#include "../sources/UniXNU-sheng/package/ShengGpr.h"', '#include "ShengGpr.h"'))
adsp_c_objs.append(compile_c(pad_ar_c, ADSP_OUT / 'PadAudioReach.o',
                             record=C_RECORD, extra=adsp_c_inc))
adsp_c_objs.append(compile_c(KITS / 'Tb321fuAw88461.c', ADSP_OUT / 'Tb321fuAw88461.o',
                             record=C_RECORD, extra=adsp_c_inc))

adsp_obj = compile_cpp(KITS / 'Tb321fuAdsp.cpp', ADSP_OUT / 'Tb321fuAdsp.o',
                       extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS), '-I', str(LEGACY_SHENG_PKG)))
fastrpc_obj = compile_cpp(KITS / 'Tb321fuFastRpc.cpp', ADSP_OUT / 'Tb321fuFastRpc.o',
                          extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS),
                                 '-I', str(LEGACY_SHENG_PKG), '-I', str(SENSOR_REG_DIR)))
sensors_obj = compile_cpp(KITS / 'Tb321fuSensors.cpp', ADSP_OUT / 'Tb321fuSensors.o',
                          extra=('-Oz', '-DTB321FU_IPADOS27=1', '-I', str(KITS), '-I', str(LEGACY_SHENG_PKG)))

# Pure-kernel NativeIOA2Audio bound against iPad 24A446 com.apple.iokit.IOAudio2Family
IOA2_DIR = next(
    (p for p in (DRIVERS / 'NativeIOA2Audio', WORKSPACE / 'refs/UniXNU/drivers/NativeIOA2Audio')
     if (p / 'src/NativeIOA2Audio.cpp').is_file()),
    None,
)
require(IOA2_DIR is not None, 'missing NativeIOA2Audio driver directory')
KC_DECOMP = next(
    (p for p in (ROOT / 'out/ipsw/24A446/kernelcache.decompressed',
                 WORKSPACE / 'refs/UniXNU/out/ipsw/24A446/kernelcache.decompressed')
     if p.is_file()),
    None,
)
require(KC_DECOMP is not None and sha(KC_DECOMP) == KERNELCACHE_SHA,
        'missing or mismatched iPad 24A446 kernelcache.decompressed for IOAudio2 ABI verification')
ioa2_bindings_src = KITS / 'IOAudio2Bindings_ipad24A446.S'
require(ioa2_bindings_src.is_file(), f'missing {ioa2_bindings_src}')
# Verify every IOA2_THUNK target in IOAudio2Bindings_ipad24A446.S lands on a real BTI c (0xd503245f) entry.
_kc_bytes = KC_DECOMP.read_bytes()
_kc_segs = []
_off = 32
for _ in range(struct.unpack_from('<I', _kc_bytes, 16)[0]):
    _cid, _csz = struct.unpack_from('<II', _kc_bytes, _off)
    if _cid == 0x19:
        _vm, _vs, _fo, _fs = struct.unpack_from('<QQQQ', _kc_bytes, _off + 24)
        _kc_segs.append((_vm, _fo, _fs))
    _off += _csz
_thunks = re.findall(r'^\s*IOA2_THUNK\s+(\S+)\s*,\s*(0x[0-9a-fA-F]+)\s*,\s*(0x[0-9a-fA-F]+)',
                     ioa2_bindings_src.read_text(), re.M)
require(len(_thunks) == 46, f'Expected 46 IOA2_THUNK entries in {ioa2_bindings_src.name}, got {len(_thunks)}')
for _sym, _lo0, _lo1 in _thunks:
    _unslid = ((0xfffffff0 << 32) | (int(_lo1, 16) << 16) | int(_lo0, 16)) - slide
    _foff = next((_fo + (_unslid - _vm) for _vm, _fo, _fs in _kc_segs if _vm <= _unslid < _vm + _fs), None)
    require(_foff is not None and struct.unpack_from('<I', _kc_bytes, _foff)[0] == 0xd503245f,
            f'IOAudio2 thunk {_sym} -> {_unslid + slide:#x} does not land on BTI c in iPad 24A446')
del _kc_bytes

from tb321fu_ipados27_audio_clock import stage as stage_ioa2_clock  # noqa: E402
ioa2_clock_dir = ADSP_OUT / 'clock'
ioa2_core_src = stage_ioa2_clock(IOA2_DIR, ioa2_clock_dir)
ioa2_includes = ('-I', str(ioa2_clock_dir), '-I', str(IOA2_DIR / 'include'))
ioa2_core_obj = compile_c(ioa2_core_src, ADSP_OUT / 'NativeIOA2Core.o',
                          record=C_RECORD, extra=('-Oz', '-mgeneral-regs-only', *ioa2_includes))
ioa2_raw_s = ADSP_OUT / 'NativeIOA2Audio.raw.s'
ioa2_patched_s = ADSP_OUT / 'NativeIOA2Audio.patched.s'
# This pinned IOAudio2 driver predates the upstream endpoint callback. Wake
# the board worker after startIO publishes the ring state, before one 85 ms
# wrap can elapse. Preserve the filename for the late C++ initializer.
ioa2_endpoint_src = ADSP_OUT / 'NativeIOA2Audio.cpp'
ioa2_source = (IOA2_DIR / 'src/NativeIOA2Audio.cpp').read_text()
ioa2_clock_header = '#include "NativeIOA2Core.h"'
require(ioa2_source.count(ioa2_clock_header) == 1, 'NativeIOA2 clock header drift')
# The C core and its C++ owner must agree on the private clock state size.
ioa2_source = ioa2_source.replace(ioa2_clock_header, '#include "clock/NativeIOA2Core.h"')
ioa2_start = '        incServiceCounter(1u);\n        armTickCall();'
require(ioa2_source.count(ioa2_start) == 1, 'NativeIOA2Audio startIO hook drift')
ioa2_endpoint_src.write_text(
    'extern "C" void tb321fu_audio_endpoint_wake(void);\n' +
    ioa2_source.replace(ioa2_start, ioa2_start + '\n        tb321fu_audio_endpoint_wake();'))
ioa2_cmd, ioa2_cwd = record_command(
    CPP_RECORD, ioa2_endpoint_src, ioa2_raw_s,
    ('-Oz', '-mgeneral-regs-only', *ioa2_includes, '-I', str(IOA2_DIR / 'abi/ios27-24A446')),
)
ioa2_cmd = ['-S' if x == '-c' else x for x in ioa2_cmd]
run(ioa2_cmd, cwd=ioa2_cwd)
run([
    sys.executable, str(IOA2_DIR / 'scripts/patch_ioa2_asm.py'),
    '--in', str(ioa2_raw_s), '--out', str(ioa2_patched_s),
    '--kernelcache', str(KC_DECOMP), '--vtable-va', '0xfffffe0008309380',
])
_apple_clang = ioa2_cmd[0]
_sdk = sdk_path()
ioa2_late_obj = ADSP_OUT / 'NativeIOA2Audio.late.o'
run([_apple_clang, '-target', TRIPLE, '-isysroot', _sdk, '-c', str(ioa2_patched_s), '-o', str(ioa2_late_obj)])
check_object(ioa2_late_obj.read_bytes(), 'NativeIOA2Audio.cpp')
ioa2_bind_obj = ADSP_OUT / 'IOAudio2Bindings_ipad24A446.o'
run([_apple_clang, '-target', TRIPLE, '-isysroot', _sdk, '-c', str(ioa2_bindings_src), '-o', str(ioa2_bind_obj)])

audio_obj = compile_cpp(KITS / 'Tb321fuAudio.cpp', ADSP_OUT / 'Tb321fuAudio.o',
                        extra=('-Oz', '-DTB321FU_IPADOS27=1', *ioa2_includes,
                               '-I', str(KITS), '-I', str(LEGACY_SHENG_PKG), '-I', str(GENI_DIR),
                               '-I', str(CAIHONG_ROOT / 'package')))
batt_raw = compile_cpp(KITS / 'Tb321fuBattery.cpp', ADSP_OUT / 'Tb321fuBattery.o',
                       extra=('-DTB321FU_IPADOS27=1', '-Oz', '-I', str(KITS), '-I', str(LEGACY_SHENG_PKG)))
batt_late = late_object(batt_raw, '__GLOBAL__sub_I_Tb321fuBattery.cpp', ADSP_OUT / 'Tb321fuBattery.late.o')
adsp_audio_batt_objects = [fw_reader_obj] + adsp_c_objs + [
    adsp_obj, fastrpc_obj, sensors_obj,
    ioa2_core_obj, ioa2_late_obj, ioa2_bind_obj, audio_obj,
    batt_late,
]
print(f'PASS: ADSP/Sensors/Audio/Battery: {len(adsp_audio_batt_objects)} objects compiled')

stage_archive = STAGE / 'libTb321fuStage3B.a'
stage_archive.unlink(missing_ok=True)
stage_objects = [
    gate1_obj, progress_obj, cpu_account_obj, daily_power_obj, stubs_obj, ipados_stubs_obj, diag_obj,
    geni_spi_obj, nvt_proto_obj, touch_obj, nvt_fw_obj, buttons_obj,
    geni_obj, bl_obj,
    rpmh_vote_obj, thermal_obj, thermal_lvl_late, cpufreq_obj, dpu_pwr_obj, link_probe_obj, rtc_obj, pwr_idle_obj,
    dualc_obj, dp_disp_obj, dpu_pcc_obj, cam_probe_obj,
    hid_late, hid_bind, hid_addr, hid_probe_late,
    usb_late, usb_bind, usb_addr,
] + iris_objects + wifi_objects + bt_objects + adsp_audio_batt_objects
run_driver_object_audit([
    disp_late, support_obj, probe_obj, gop_late, keystore_obj, keyevents_late,
    *stage_objects,
])
run(['xcrun', 'ar', 'rcs', stage_archive, *stage_objects])

def rel(path):
    try:
        return str(Path(path).relative_to(ROOT))
    except ValueError:
        try:
            return str(Path(path).resolve().relative_to(ROOT.resolve()))
        except ValueError:
            return str(Path(path).name)

source_paths = display_sources + [
    ROOT / 'scripts/tb321fu_ipados27_iris_abi.py', iris_abi_report,
    iris_vt_patch, iris_delivery_patch, iris_vt_src, *hevc_lab_sources, *sync271_sources, *vt_fixture_sources, ioa2_endpoint_src,
    ROOT / 'scripts/tb321fu_ipados27_audio_clock.py', ioa2_core_src, ioa2_clock_dir / 'NativeIOA2Core.h',
    iris_probe_in, iris_probe_src, iris_media_src, KITS / 'Tb321fuIrisStats27.inc',
    hid_src, KITS / 'Tb321fuIpados27Hid.h', hid_path, xdci_path, xhci_path,
    KITS / 'Tb321fuHidProbe27.cpp', KITS / 'Tb321fuGate1.cpp', KITS / 'Tb321fuGate1Stubs.cpp',
    KITS / 'Tb321fuIpados27Stubs.cpp', KITS / 'Tb321fuDiagSysctl.cpp', progress_src,
    KITS / 'Tb321fuDaily27.h', KITS / 'Tb321fuLoad27.h', cpu_account_src, daily_power_src,
    KITS / 'Tb321fuDailyPower27.h', KITS / 'Tb321fuCpuIdle27.h',
    KITS / 'Tb321fuGovWindow27.h', KITS / 'Tb321fuGovWatch27.h',
    KITS / 'Tb321fuBattery.cpp', KITS / 'Tb321fuBatteryGet.h', KITS / 'Tb321fuProfile.h',
    KITS / 'Tb321fuGpuGlue.cpp', KITS / 'Tb321fuGpuWake.h',
    KITS / 'Tb321fuGpuTrace.inc', KITS / 'Tb321fuMetalCounters.h',
    ROOT / 'scripts/build-tb321fu-adreno750.py', ROOT / 'scripts/build-tb321fu-ipados27.py',
    ROOT / 'scripts/prelink-tb321fu-ipados27.py',
    KITS / 'PadPlatformLock.h', KITS / 'PadRpmhVote.h', rpmh_vote_src,
    KITS / 'PadThermal.h', thermal_src, thermal_lvl_src, cpufreq_src, KITS / 'Tb321fuDpuPower.h', KITS / 'Tb321fuDpuRefresh.h', dpu_pwr_src, link_probe_src,
    KITS / 'Tb321fuPowerProto.h', rtc_src, pwr_idle_src,
    KITS / 'Tb321fuDualCArbiter.h', dualc_src,
    KITS / 'Tb321fuDpAltMode.h', dp_disp_src,
    KITS / 'Tb321fuDpuPcc.h', dpu_pcc_src,
    KITS / 'Tb321fuWifiRoam.h', KITS / 'Tb321fuWifiRuntime.cpp',
    KITS / 'Tb321fuWifiScan27.h', ROOT / 'scripts/tb321fu_ipados27_wifi.py',
    WIFI_OUT / 'WifiNet.cpp', WIFI_OUT / 'WifiScan.h',
    KITS / 'Tb321fuBluetooth.cpp', KITS / 'Tb321fuBluetoothDiscovery.h', BT_OUT / 'qbt_transport.c',
    KITS / 'Tb321fuIspCore.h', cam_probe_src,
    geni_spi_src, nvt_proto_src, touch_src, buttons_src, usb_src, KITS / 'Tb321fuUsbHalt27.h',
    KITS / 'Tb321fuBacklight.cpp', KITS / 'Tb321fuBacklightRequest.h', GENI_DIR / 'GeniI2c.c', GENI_DIR / 'GeniI2c.h',
    KITS / 'Tb321fuFastRpc.cpp', KITS / 'Tb321fuSensors.cpp', KITS / 'Tb321fuSensorsProto.h',
    KITS / 'Tb321fuOrient27.h', KITS / 'Tb321fuSensorsHid27.inc', KITS / 'Tb321fuAlsHid.inc',
    KITS / 'Tb321fuAdsp.cpp', KITS / 'Tb321fuAudio.cpp', KITS / 'Tb321fuAw88461.c', KITS / 'Tb321fuAw88461.h',
    KITS / 'Tb321fuFwReader.c', KITS / 'Tb321fuQup2VoteLock.h', KITS / 'IOAudio2Bindings_ipad24A446.S',
]
source_paths += sorted(hid_include.rglob('*.h'))
source_paths = sorted({p for p in source_paths if Path(p).is_file()})
report = dict(
    build_id=TB321FU_BUILD_ID,
    source_sha256={rel(p): sha(p) for p in source_paths},
    generated_abi_sha256=sha(OUT / 'OriginalLegacyFramebufferABI.h'),
    kernelcache_sha256=KERNELCACHE_SHA,
    compiled_object_sha256=sha(display_obj),
    archive_sha256=sha(display_archive),
    stage_archive_sha256=sha(stage_archive),
    gpu_archive_sha256=sha(ROOT / 'build/adreno740/libAdreno740.a'),
    bindings={n: hex(v) for n, v in bindings.items()},
    virtual_entries=len(slots),
    owned_entries=owned,
    inherited_native_entries=native,
    original_bindings='fixed-collection-addresses',
    original_instructions_modified=False,
)
iris_kit.verify(gpu_provider, compiled=True)
if iris_kit.bound != (report['gpu_archive_sha256'], report['source_sha256'][rel(iris_abi_report)]):
    raise SystemExit('GPU provider changed while recording the Iris build')
(OUT / 'build-report.json').write_text(json.dumps(report, indent=2) + '\n')
print(f'PASS: built {stage_archive} ({len(stage_objects)} objects)')
print(f'Built the TB321FU iPadOS 27 Legacy backend on {BUILD}: {len(owned)} owned, {len(native)} native, {len(bindings)} original bindings')

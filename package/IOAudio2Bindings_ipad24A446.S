// SPDX-License-Identifier: BSD-2-Clause-Patent
// Jump thunks into stock prelinked com.apple.iokit.IOAudio2Family for TB321FU
// iPadOS 27.0.1 (24A446, kernelcache sha256 38e6d9fa5f789b8228f4617ef4c6d2a3fd8ab564abdc9b62920f1db53fc1780a).
// Slid collection base: 0xfffffff007004000 (collection_slide = 0x1f000000000);
// IOAudio2Family.__TEXT_EXEC = 0xfffffff00a082b90..0xfffffff00a088bb0 (+0x0ff380 vs iPhone 24A446).
// Every target is verified at build time to land on an exact 0xd503245f (BTI c) entry.
.macro IOA2_THUNK name, lo0, lo16, lo32, lo48
.p2align 2
.globl \name
\name:
    bti c
    adrp x16, _vm_kernel_slide@PAGE
    ldr x16, [x16, _vm_kernel_slide@PAGEOFF]
    movz x17, #\lo0
    movk x17, #\lo16, lsl #16
    movk x17, #\lo32, lsl #32
    movk x17, #\lo48, lsl #48
    add x16, x16, x17
    br x16
.endm

.text
// Constructor / Destructor
// IOAudio2Device::IOAudio2Device(const OSMetaClass *) @ 0xfffffff00a084f70
IOA2_THUNK __ZN14IOAudio2DeviceC2EPK11OSMetaClass, 0x4f70, 0x0a08, 0xfff0, 0xffff
// IOAudio2Device::~IOAudio2Device() (D2) @ 0xfffffff00a084fe0
IOA2_THUNK __ZN14IOAudio2DeviceD2Ev, 0x4fe0, 0x0a08, 0xfff0, 0xffff

// IOService overrides implemented by IOAudio2Device
// free() @ 0xfffffff00a085234
IOA2_THUNK __ZN14IOAudio2Device4freeEv, 0x5234, 0x0a08, 0xfff0, 0xffff
IOA2_THUNK _native_ioa2_super_free, 0x5234, 0x0a08, 0xfff0, 0xffff
// init(OSDictionary *) @ 0xfffffff00a0851e4
IOA2_THUNK __ZN14IOAudio2Device4initEP12OSDictionary, 0x51e4, 0x0a08, 0xfff0, 0xffff
// setProperties(OSObject *) @ 0xfffffff00a085650
IOA2_THUNK __ZN14IOAudio2Device13setPropertiesEP8OSObject, 0x5650, 0x0a08, 0xfff0, 0xffff
// configureReport @ 0xfffffff00a086584
IOA2_THUNK __ZN14IOAudio2Device15configureReportEP19IOReportChannelListjPvS2_, 0x6584, 0x0a08, 0xfff0, 0xffff
// updateReport @ 0xfffffff00a08643c
IOA2_THUNK __ZN14IOAudio2Device12updateReportEP19IOReportChannelListjPvS2_, 0x643c, 0x0a08, 0xfff0, 0xffff
// start(IOService *) @ 0xfffffff00a08531c
IOA2_THUNK __ZN14IOAudio2Device5startEP9IOService, 0x531c, 0x0a08, 0xfff0, 0xffff
IOA2_THUNK _native_ioa2_super_start, 0x531c, 0x0a08, 0xfff0, 0xffff
// stop(IOService *) @ 0xfffffff00a0855d4
IOA2_THUNK __ZN14IOAudio2Device4stopEP9IOService, 0x55d4, 0x0a08, 0xfff0, 0xffff
// newUserClient @ 0xfffffff00a085aec
IOA2_THUNK __ZN14IOAudio2Device13newUserClientEP4taskPvjP12OSDictionaryPP12IOUserClient, 0x5aec, 0x0a08, 0xfff0, 0xffff

// IOAudio2Device virtual methods (vt+0x540 .. vt+0x620)
// 0x540 isIOEngineRunning() const @ 0xfffffff00a08573c
IOA2_THUNK __ZNK14IOAudio2Device17isIOEngineRunningEv, 0x573c, 0x0a08, 0xfff0, 0xffff
// 0x548 startIOEngine() @ 0xfffffff00a08574c
IOA2_THUNK __ZN14IOAudio2Device13startIOEngineEv, 0x574c, 0x0a08, 0xfff0, 0xffff
IOA2_THUNK _native_ioa2_super_startIOEngine, 0x574c, 0x0a08, 0xfff0, 0xffff
// 0x550 stopIOEngine() @ 0xfffffff00a08587c
IOA2_THUNK __ZN14IOAudio2Device12stopIOEngineEv, 0x587c, 0x0a08, 0xfff0, 0xffff
IOA2_THUNK _native_ioa2_super_stopIOEngine, 0x587c, 0x0a08, 0xfff0, 0xffff
// 0x558 startIOEngineWithFlags(uint32_t, uint64_t *) @ 0xfffffff00a0859a8
IOA2_THUNK __ZN14IOAudio2Device22startIOEngineWithFlagsEjPy, 0x59a8, 0x0a08, 0xfff0, 0xffff
IOA2_THUNK _native_ioa2_super_startIOEngineWithFlags, 0x59a8, 0x0a08, 0xfff0, 0xffff
// 0x560 stopIOEngineWithFlags(uint32_t, uint64_t *) @ 0xfffffff00a085a0c
IOA2_THUNK __ZN14IOAudio2Device21stopIOEngineWithFlagsEjPy, 0x5a0c, 0x0a08, 0xfff0, 0xffff
IOA2_THUNK _native_ioa2_super_stopIOEngineWithFlags, 0x5a0c, 0x0a08, 0xfff0, 0xffff
// 0x568 @ 0xfffffff00a085a70
IOA2_THUNK __ZN14IOAudio2Device12_ioa2Slot568Eyyyyyy, 0x5a70, 0x0a08, 0xfff0, 0xffff
// 0x570 getIOEngineStatus() const @ 0xfffffff00a085aac
IOA2_THUNK __ZNK14IOAudio2Device17getIOEngineStatusEv, 0x5aac, 0x0a08, 0xfff0, 0xffff
IOA2_THUNK _native_ioa2_super_getIOEngineStatus, 0x5aac, 0x0a08, 0xfff0, 0xffff
// 0x578 @ 0xfffffff00a085a7c
IOA2_THUNK __ZN14IOAudio2Device12_ioa2Slot578Ejjj, 0x5a7c, 0x0a08, 0xfff0, 0xffff
// 0x580 @ 0xfffffff00a085a8c
IOA2_THUNK __ZN14IOAudio2Device12_ioa2Slot580Ejj, 0x5a8c, 0x0a08, 0xfff0, 0xffff
// 0x588 @ 0xfffffff00a085a9c
IOA2_THUNK __ZN14IOAudio2Device12_ioa2Slot588Eyyyyyy, 0x5a9c, 0x0a08, 0xfff0, 0xffff
// 0x590 @ 0xfffffff00a085da0
IOA2_THUNK __ZN14IOAudio2Device12_ioa2Slot590EP24IOAudio2DeviceUserClient, 0x5da0, 0x0a08, 0xfff0, 0xffff
// 0x598 registerNotificationPort(ipc_port *, uint32_t, uint32_t) @ 0xfffffff00a085e58
IOA2_THUNK __ZN14IOAudio2Device24registerNotificationPortEP8ipc_portjj, 0x5e58, 0x0a08, 0xfff0, 0xffff
// 0x5a0 sendSingleNotification @ 0xfffffff00a085e88
IOA2_THUNK __ZN14IOAudio2Device22sendSingleNotificationEjjjjyy, 0x5e88, 0x0a08, 0xfff0, 0xffff
// 0x5a8 sendMultiNotification @ 0xfffffff00a085ef4
IOA2_THUNK __ZN14IOAudio2Device21sendMultiNotificationEjPK20IOAudio2Notification, 0x5ef4, 0x0a08, 0xfff0, 0xffff
// 0x5b0 clientMemoryForType @ 0xfffffff00a085fec
IOA2_THUNK __ZN14IOAudio2Device19clientMemoryForTypeEjPjPP18IOMemoryDescriptor, 0x5fec, 0x0a08, 0xfff0, 0xffff
// 0x5b8 setControlValue @ 0xfffffff00a086170
IOA2_THUNK __ZN14IOAudio2Device15setControlValueEjjPj, 0x6170, 0x0a08, 0xfff0, 0xffff
// 0x5c0 setMultiControlValue @ 0xfffffff00a086188
IOA2_THUNK __ZN14IOAudio2Device20setMultiControlValueEPjS0_yPy, 0x6188, 0x0a08, 0xfff0, 0xffff
// 0x5c8 moveBlockControlData @ 0xfffffff00a086198
IOA2_THUNK __ZN14IOAudio2Device20moveBlockControlDataEjjj, 0x6198, 0x0a08, 0xfff0, 0xffff
// 0x5d0 requestConfigChange @ 0xfffffff00a0861a8
IOA2_THUNK __ZN14IOAudio2Device19requestConfigChangeEjjyy, 0x61a8, 0x0a08, 0xfff0, 0xffff
// 0x5d8 handleConfigChange @ 0xfffffff00a0862cc
IOA2_THUNK __ZN14IOAudio2Device18handleConfigChangeEP20IOAudio2Notificationy, 0x62cc, 0x0a08, 0xfff0, 0xffff
// 0x5e0 @ 0xfffffff00a0863b8
IOA2_THUNK __ZN14IOAudio2Device12_ioa2Slot5e0EPvy, 0x63b8, 0x0a08, 0xfff0, 0xffff
// 0x5e8 requestStreamFormatChange @ 0xfffffff00a0863c8
IOA2_THUNK __ZN14IOAudio2Device25requestStreamFormatChangeEjP14IOAudio2Formaty, 0x63c8, 0x0a08, 0xfff0, 0xffff
// 0x5f0 setStreamActive @ 0xfffffff00a0863d8
IOA2_THUNK __ZN14IOAudio2Device15setStreamActiveEjj, 0x63d8, 0x0a08, 0xfff0, 0xffff
// 0x5f8 exchangeData @ 0xfffffff00a0863e4
IOA2_THUNK __ZN14IOAudio2Device12exchangeDataEjjj, 0x63e4, 0x0a08, 0xfff0, 0xffff
// 0x600 setClientDescription @ 0xfffffff00a0863f4
IOA2_THUNK __ZN14IOAudio2Device20setClientDescriptionEyx, 0x63f4, 0x0a08, 0xfff0, 0xffff
// 0x608 getIOBufferForStream @ 0xfffffff00a086400
IOA2_THUNK __ZN14IOAudio2Device20getIOBufferForStreamEjPjPP18IOMemoryDescriptor, 0x6400, 0x0a08, 0xfff0, 0xffff
// 0x610 getDataExchangeBlock @ 0xfffffff00a086410
IOA2_THUNK __ZN14IOAudio2Device20getDataExchangeBlockEjPjPP18IOMemoryDescriptor, 0x6410, 0x0a08, 0xfff0, 0xffff
// 0x618 getBlockControlBuffer @ 0xfffffff00a086420
IOA2_THUNK __ZN14IOAudio2Device21getBlockControlBufferEjPjPP18IOMemoryDescriptor, 0x6420, 0x0a08, 0xfff0, 0xffff
// 0x620 performConfigChange @ 0xfffffff00a086430
IOA2_THUNK __ZN14IOAudio2Device19performConfigChangeEP20IOAudio2Notification, 0x6430, 0x0a08, 0xfff0, 0xffff

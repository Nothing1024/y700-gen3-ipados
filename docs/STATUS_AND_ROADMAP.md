<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# TB321FU iPadOS 27.0.1 (`24A446`) 阶段性进展与未闭环路线图

> **当前总结论**：本项目处于 **阶段性工程预览态（Experimental Stage WIP — 并未达到日用级别 / Not Daily-Driver Ready）**，已完成从 `Gate-0`（编译/单测）→ `Gate-1`（8 核 PAC / `TGran16` 纯 RAM 探针）→ `Gate-2`（独立分区落盘 + `SpringBoard` 桌面 + 120/165 Hz `RGBA16F` 直出 + `NativeMetal V2` + 触控/背光/传感器/无线底座）的打通，但**尚未达到日用级别，不满足日用验收标准**。

---

## 一、已闭环并经真机实证的阶段性成果

1. **8 核 `arm64e` 内核、内存与硬件能力基线**
   - `xnu-12377.121.6`（`24A446`）应用完整板级补丁链（含 `union`/`bindfs` `vnode_rele_ext` 引用计数修复、微秒时钟换算与 `arm64` inner-shareable 修正），`driver_obj_audit.py` 全部目标文件零栈溢出、零裸 MMIO 违规。
   - Gate-1 与 Gate-2 真机确认 8 核 `cpu=0..7` EL1 `FEAT_PAuth`（`keys=0x1f pacia=1 autia=1`）全通，且硬件支持 **`TGran16=1`**（为后续 16 KiB 混合页迁移扫清硬件疑虑）；`DarwinBoot` 稳定管理 `12.00 GiB` 连续高内存窗口（配合 `vm_compression_limit=262144` 解决 4K 页 compressor VA 越界问题）。
2. **双系统 / 三系统动态 `"ipados"` 存储隔离与双窗口 `VerifiedRoot`**
   - `ShengUfs` 驱动层（`patches/shengufs-tb321fu-dualboot-zerocopy.patch`）在校验主 GPT 头与分区表 CRC32 及全表无重叠后，动态锁死名为 `"ipados"` 的专属分区（兼容双系统 `sda17` 与三系统 `sda18`），从 SCSI 读写层物理拦截对 Android `sda1..sda16` 和 macOS `sda17 ("unixnu")` 的一切访问。
   - `OS + SystemOS` 双窗口 `SHNGROOT v2`（`15,753,805,824 B` = `3,756 × 4 MiB`）与 48 GiB 持久化 APFS Data 卷连续跨百余次限时 RAM 引导保持代数与头部 CRC 一致。
3. **120 Hz / 165 Hz `RGBA16F (RGhA)` DPU 零欠载直出与背光唤醒**
   - 通过硬件 `FRQ_MEASURE_CTL` 查明 SM8650 Lucid OLE `DISP_CC_PLL0` 在 `PLL_RESET_N=1` 下缺少 `BIT(14)/BIT(13)` 动态锁存会导致 `MDP_CLK` 卡在 `325.24 MHz`（引发下部白屏欠载）；补齐动态锁存（实测 `514.42 MHz`）、C-PHY 分频、双 DSI PHY 时序、13 包 `cmd_set 0x25`、`VBIF_RT` QoS 与 `CB3_TCR` 后，实现 120 Hz / 165 Hz 全屏 `RGhA` 双 VIG 零欠载直出（实测 100s 内 `3344/3373` 帧直出，确认延迟均值 `5.68–8.03 ms`）。
   - `Tb321fuBacklight.cpp` KTZ8866 I2C 调光配合 `UniXNUAppSync.dylib`（`scripts/appsync/Tb321fuBacklightMode.m`）解决 `24A446` `CoreBrightness` 无 `CBFrameLink` 导致的唤醒黑屏。
4. **`NativeMetal V2` (`ios27` 4K) GPU 加速与基础应用自检**
   - `NativeAdrenoMetal.bundle` 离屏绘制、Blit 读回、SQLite、中英/Emoji 混排文字、PDF、三帧透明 APNG、WebP 及 JPEG 8 方向像素逐字节校验在实机后台套件中全部通过。
5. **`APPS_SMMU` 固定 CB 隔离、传感器、电池、无线与纯内核 `IOAudio2` 底座**
   - 固定隔离 `APPS_SMMU` 上下文库（Touch `CB70`、Wi-Fi `CB69`、Audio `CB68`、Iris33 `CB67,65..6`、FastRPC `CB66`）。
   - `ADSP` `354 ms` 就绪，状态栏真实电池（`Tb321fuBattery`）、`stk3a5x` 环境光（`AppleHIDALSService`）、IMU 250 ms 迟滞自动旋转（`'ashd'` SPU 客户端）与 `bu52053nvx` 霍尔开合事件已打通。
   - 新增 `package/IOAudio2Bindings_ipad24A446.S`（46 项经 `kernelcache` `BTI c` 指令校验的 `IOAudio2` thunk）与双 `AW88461` 驱动底座。

---

## 二、阻止当前版本日用的三大未闭环问题与代码攻关锚点

### 阻碍 1：系统级 `VideoToolbox` / `AVAssetReader` 视频硬解零图回调（`-12911` / `-11800`）

- **实测现象拆解**：
  1. **驱动层硬件解码本身已通**：板端 `QcomIris` VPU 3.3 对 720p H.264 与 HEVC 各 30 帧裸码流解码输出的 `82,944,000` 字节 NV12 像素逐字节 100% 匹配；
  2. **CPU 软解 + Metal 离屏换色已通**：720p / 1080p 软解与 BT.709 换色逐帧 CRC 校验通过；
  3. **系统框架层交图失败**：在无窗口后台诊断进程中调用 `VideoToolbox` 硬解首包返回 `-12911`、零图；调用 `AVAssetReader` 请求 `420v`（无论 HEVC 还是未压缩灰阶对照）仅收到空标记、零图，请求原格式 `2vuy` 失败于 `-11800`（而对同一文件字节绕开 Reader 直接做像素转换 `1,382,400` 字节 CRC `7231FB6D` 全对）。
- **下一步优先动作（社区协查重点）**：
  - 使用具备正常 Apple 开发者签名的环境将 **[`tools/tb321fu-check27`](../tools/tb321fu-check27/README.md)**（详见 [`CHECK27_CONTRIBUTING.md`](CHECK27_CONTRIBUTING.md)）安装到平板**真实前台窗口**，用同一组无声样片对比前台 `AVSampleBufferDisplayLayer` / `VTDecompressionSession` 与后台无窗口进程的错误链、共享 `CVPixelBufferPool` `IOSurface` 分配及实际可见画面，定位究竟受限于后台进程权限/共享池属性还是 `VtHost.cpp` 跨层表面交付。

### 阻碍 2：开机后高 CPU 忙率（`~97.9%`）与持续空载发热未收敛

- **实测现象**：在 95 秒限时 RAM 引导窗口的 65–80 秒区间，即便末段无新增 GPU 提交，八核累计忙率仍维持在 `97%–99%`，CPU 测点峰值达 `95.9°C`（底层温控限速至 `68%–76%` 生效保护，回 Android 后热状态正常归零）。
- **下一步代码锚点**：
  - 延长单次观测窗口（区分首次启动后台索引/图标服务相位与 3–5 分钟后的稳态空闲）；
  - 排查 iPadOS 27 `launchd` 驻留守护进程（如缺失基带/SEP/Biometric 硬件引起的系统服务高频重试循环），参照 `y700-gen3-macos` 的 `absent-service` / `disabled-jobs` 策略按实测采样精准收敛高耗电后台进程。

### 阻碍 3：UI 滑动跟手度 3 处管线瓶颈与第 24c 轮设置页无线列表二分

1. **接通 `Type-5 IOMobileFramebuffer` 硬件 VSync 客户端投递**
   - 锚点：`scripts/build-tb321fu-ipados27.py` 中 `NativeLegacyDisplay` 的 VBL 客户端回调路径。当前实机采集中 `vsyncSent = 0`，`QuartzCore` 退回自由定时器，与 DPU `GIC INTID 115` 硬件 VBlank 存在相位漂移。
2. **在 `vmm-present=1` 下恢复桌面 32-bit `BGRA` 合成（砍半显示带宽：`32.77 MB → 16.38 MB`/帧）**
   - 锚点：`board.toml` 虽传入 `fb-bgra=1`，但 `vmm-present=1` 令 `24A446` `QuartzCore` (`CADeviceIsVirtualized`) 强制分配 64-bit `RGhA`；可通过 `text_fixups` 或 `UniXNUAppSync.dylib` 对齐 `backboardd` EDR Headroom 策略切回 `BGRA` 直出。
3. **解除 `tb-fb=3` 下的全局 GPU 空闲等待，改为按显示槽位（Per-Slot）细粒度 Fence 流水线**
   - 锚点：`scripts/build-tb321fu-ipados27.py` (`gopDirectPipeline` / `gpuWrote`) 与 `package/Tb321fuFp16Display.inc`。
4. **第 24c 轮“设置 → Wi-Fi / 蓝牙列表不显示”零编译二分**
   - 第 22 轮静音基线（`adsp=0 battery=0 audio=0`）已人工确认设置页可连 Wi-Fi、可搜蓝牙；第 24c 轮默认包（`--quiet`）与 `--muted` / `--full` 可直接二分验证是 `Preferences.app` 查询 `IOPMPowerSource` / `IOAudio2` / `'ashd'` SPU 服务发生 XPC 同步阻塞，还是 38 信道 `APPLE80211_IOC_SCAN_RESULT` `copyout` / `BlueTool` 经典蓝牙 `HCI_Inquiry` 过滤差异所致。

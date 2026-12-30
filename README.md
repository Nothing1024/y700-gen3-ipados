# Lenovo Legion Y700 Gen 3 (TB321FU) — iPadOS 27.0.1 Port（阶段性工程开源 · 未达日用级别）

基于 [UniXNU](https://github.com/UniXNU/UniXNU) 的 **联想拯救者 Y700 第三代（2025 / `TB321FU` / `kirby`）** 原生 **iPadOS 27.0.1（`24A446`, `arm64e`, 4 KiB 页）** 板级移植 **阶段性开源仓库（Experimental Stage Work-in-Progress）**。

> [!IMPORTANT]
> **定位声明：本项目当前仅为 iPadOS 移植的阶段性工程工作，尚未达到日用级别（Not Daily-Driver Ready）！**
> 1. **非日用状态**：当前版本已完成内核、双/三系统隔离存储、`SpringBoard` 桌面、120/165 Hz `RGBA16F` DPU 硬件直出、`NativeMetal V2` (`ios27` 4K) GPU 渲染、触控、背光与传感器/无线底座的真机拉起验证，但**仍存在系统 `VideoToolbox` 硬解零图回调（`-12911`）、启动后 CPU 高占用发热、桌面硬件 VSync 锁相及部分外设交互未闭环等硬性阻碍，不适合作为日常平板系统使用**。
> 2. **需要日用稳定系统请用 macOS 仓**：如果你希望在 Y700 三代上获得已闭环、低功耗且支持免电脑双系统日常使用的桌面系统，请使用姊妹仓库 **[`Nothing1024/y700-gen3-macos`](https://github.com/Nothing1024/y700-gen3-macos)**（本仓库支持与 `y700-gen3-macos` 无损组成 **Android 16 + macOS 27.3 + iPadOS 27.0.1 三系统分区共存**）。
> 3. **强制纯内存引导（`fastboot boot` ONLY）**：为保障阶段性实验绝对可逆，本仓库**仅开放 `fastboot boot` 纯内存零写盘引导**（故意不提供任何刷写 `boot_<slot>` 的持久化引导脚本），任何时候长按电源键或到期暖重启均可 100% 无损返回原厂 Android 16。

> [!WARNING]
> **高风险底层实验项目，风险自负（No Warranty）**
> - 初次划分独立 `ipados` 分区前，**必须**提前备份全盘主备 GPT、全部身份/校准分区及原厂引导分区，并备好同版本官方 9008 线刷包作为终极救砖底线。
> - 本仓库 **不包含** 任何 Qualcomm / Lenovo 专有固件二进制（`.bin` / `.mbn` / `.fw` / `.elf` / `.tlv` / 传感器 JSON / 生成的 `FirmwareBytes.inc`），也 **不包含** 任何 Apple iPadOS IPSW 镜像或提取物。使用者须从自有设备合法提取固件（参见 [`proprietary-files.txt`](proprietary-files.txt)）。

**核心文档导航**：
[阶段性进展与未闭环卡点路线图](docs/STATUS_AND_ROADMAP.md) · [从零建盘与构建指南 (双系统 / 三系统)](docs/FIRST_TIME_INSTALL.md) · [纯内存启动与限时遥测诊断](docs/BOOT_AND_DIAGNOSTICS.md) · [`Check27` 前台签名协查指南](docs/CHECK27_CONTRIBUTING.md) · [安全红线 / FAQ / 回滚救砖](docs/FAQ_AND_RECOVERY.md) · [工程踩坑记录](docs/LESSONS_LEARNED.md) · [AI 助手硬红线 (`AGENTS.md`)](AGENTS.md) · [专有固件清单](proprietary-files.txt)

---

## 为什么在当前阶段开源？

1. **固化已打通的 iPadOS 27 (`24A446`) 硬件与内核底座**：把 8 核 `arm64e` PAC、动态双/三系统 `"ipados"` 分区硬锁、双窗口 `VerifiedRoot`、SM8650 Lucid OLE `DISP_CC_PLL0` 动态锁存（120/165 Hz `RGBA16F` 零欠载直出）、`NativeMetal V2` (`ios27` 4K) GPU 栈、`IOAudio2` 46 项 `BTI c` 绑定等阶段性成果整理为**零本地缓存依赖、可从零干净复现**的独立仓库。
2. **开放社区协同攻关入口（尤其是 `VideoToolbox` 前台签名验证）**：当前驱动层 `QcomIris` 裸解 H.264/HEVC 30 帧像素逐字节校验已全通，但系统 `VideoToolbox` / `AVAssetReader` 路径在无签名的后台限时探针下仍回调 `-12911` 零图。仓库完整附带了 **[`tools/tb321fu-check27`](tools/tb321fu-check27/README.md)** 前台 Xcode 诊断工程套件，欢迎拥有正常 Apple 开发者签名与同款设备的开发者协助实测前台交付链路。

---

## 硬件平台与分区拓扑

| 项目 | 规格与当前 iPadOS 27 适配配置 |
|---|---|
| 设备型号 | Lenovo Legion Y700 Gen 3 (`TB321FU` / `kirby`) |
| SoC | Qualcomm Snapdragon 8 Gen 3 (`SM8650P` / PineappleP v2)，8 核 `arm64e` EL1 PAC + `TGran16=1` 已真机验证 |
| GPU | Adreno 750v2 (`0x43051401`)，最高 `903 MHz`（`nt01-gx-lvl=12`），`UniXNU/NativeMetal V2`（`ios27` 4 KiB 扁平 bundle） |
| 内存 | 12 GiB 可用高内存窗口（`owned_memory_size = 0x300000000`，`vm_compression_limit = 262144`） |
| 显示与背光 | 8.8" CSOT NT36523N LCD，`1600×2560`，DPU 双管 `RGBA16F (RGhA)` 120 Hz / 165 Hz 直出 + KTZ8866 背光（`UniXNUAppSync` `Tb321fuBacklightMode.m`） |
| 触控 | Novatek NT36523N 分段 SPI 多点触控（`QcomGeniSpi` + `NativeHidInput` 207 槽 `24A446` iOS ABI） |
| 存储与多系统隔离 | UFS 4.0，`ShengUfs` 驱动级动态硬锁 LUN0 上名为 **`"ipados"`** 的专属 GPT 分区（物理阻断对 Android `sda1..sda16` 与 macOS `sda17 "unixnu"` 的一切读写）：<br>• **双系统布局**：`sda16 (userdata)` + **`sda17 (ipados, 默认 64G)`**<br>• **三系统布局**：`sda16 (userdata)` + **`sda18 (ipados, 默认 64G)`** + `sda17 (unixnu, 32G/150G macOS)` |
| 目标系统 | **iPadOS 27.0.1（`24A446`）**，ADT 机型标识 `iPad17,3` (`J820AP` / `chip-id 0x8142`)，XNU `12377.121.6`，当前 `4 KiB` 页基线 |

---

## 阶段性适配状态矩阵（已验证 vs 日用阻碍）

> 详细测量数据、错误码与代码定位锚点请查阅 **[docs/STATUS_AND_ROADMAP.md](docs/STATUS_AND_ROADMAP.md)**。

| 子系统 | 当前阶段状态 | 已真机验证范围 | 距离日用的未闭环问题 |
|---|---|---|---|
| **CPU / SMP / PAC / Ramoops** | **底座已通（功耗待收敛）** | 8 核上线、8 核 EL1 PAC 与 `TGran16=1` 实测通过；Gunyah WDT 保活 + `--autoreset` 限时自动暖重启回 Android；31 副本 ECC Ramoops 多数表决日志解码 | **【日用阻碍 1】** 启动后 65–80s 八核忙率仍约 `97.9%`（CPU 峰值 `~95.9°C`），持续空载降频回落与待机续航尚未闭环 |
| **存储 / 双窗口 VerifiedRoot / Data** | **已验证** | `OS + SystemOS` 双窗口 `SHNGROOT v2`（`14.67 GiB`）+ 48 GiB 持久化 APFS Data 卷连续跨百余次 RAM 引导读写与卷头 CRC 校验通过；三系统下 macOS `sda17` 100% 零改动 | 每次 RAM 引导正常系统活动会增加 Data 已分配页（约 `130–160 MiB`/次），长时文件完整性仍需扩展窗口验收 |
| **桌面 / GPU (`NativeMetal V2`)** | **底座已通** | `SpringBoard`、`backboardd`、`Preferences`、`lockdownd` 正常拉起；`NativeAdrenoMetal.bundle` (`ios27` 4K, 594 `blr` + 57 `br` PAC 跳板) 离屏绘制、APNG、WebP、JPEG 8 方向与混排文字像素零误差 | 缺真实第三方大型 App / 3D 游戏长时帧率测试；`HEIC` 硬件/色彩复制路径在后台自检中仍超差 |
| **显示 (120/165 Hz `RGBA16F` 直出) 与背光** | **直出已通（跟手度待优）** | 修复 SM8650 Lucid OLE `DISP_CC_PLL0` 动态锁存（`514.42 MHz`），实现 120 Hz / 165 Hz 全屏 `RGhA` 双管零欠载扫描直出（直出占比 `>99%`）及 GOP 回退保护；KTZ8866 I2C 背光 + 修复 `CoreBrightness` 唤醒黑屏 | **【日用阻碍 2】** ① `Type-5 IOMobileFramebuffer` 硬件 VSync 客户端回调尚未接通（`vsyncSent=0`，`QuartzCore` 走自由定时器易撞帧）；② `vmm-present=1` 强制分配 64-bit `RGhA`（双倍带宽，待切回 32-bit `BGRA`）；③ 单槽全局 GPU fence 阻塞待改为按槽流水线 |
| **视频编解码 (`QcomIris` / VT)** | **【核心卡点】** | 板端 `QcomIris` VPU 3.3 裸解 720p H.264/HEVC 各 30 帧（`82.9 MB` 像素）逐字节 100% 匹配；CPU NEON 软解 720p/1080p + Metal 换色核验通过 | **【日用阻碍 3】** 走系统 `VideoToolbox` / `AVAssetReader` 解码时回调 `-12911` / `-11800` 或仅交付空标记、应用层零图；需用正常开发者签名安装 `Check27` 前台工程拆解前后台与共享池差异 |
| **触控与 SEE 传感器** | **底座已通** | Novatek SPI 触控注册与人工单指滑动进设置已确认；ADSP PAS (`354 ms`) + `stk3a5x` ALS 自动亮度、IMU 自动旋转、霍尔皮套开合事件链路打通 | 多指并发、系统四边手势完整度、端到端触控延迟与真实休眠唤醒恢复需现场逐项验收 |
| **Wi-Fi 7 & 蓝牙 (`WCN7850`)** | **扫描在线（24c 列表待收口）** | `Ath12kWifi`（`SHENG_WIFI_ETHERNET=0` + `ios` `wpa_supplicant`）向 `wifid` 交付 33–45 条 BSS 扫描结果；蓝牙 `UART.SK` 16 KiB 硬中断环 `fifo_flt=0`、LE 扩展扫描回执正常；早期 `quiet22` 基线人工确认设置页可连 Wi-Fi / 搜蓝牙 | 第 24c 轮合并开启 ADSP/电池/音频后设置页出现看不到无线设备列表的交互回归（二分定位清单已写入 [`docs/STATUS_AND_ROADMAP.md`](docs/STATUS_AND_ROADMAP.md)）；外设配对与断线重连待测 |
| **电池 / 音频 (`NativeIOA2Audio`)** | **实验静音保护态** | 状态栏真实电池（`% / mV / mA / °C / cycles`）已上报；纯内核 `NativeIOA2Audio`（`IOAudio2Bindings_ipad24A446.S` 46 项 `BTI c` 绑定 + 双 `AW88461`）已编译并通过主机时钟状态机审计 | 后期调测全程遵循**绝对静音保护**（默认打包 `--quiet` / `--muted` 不拉起扬声器功放），外放听感、耳机/蓝牙音频路由、麦克风与充放电续航均未做日用放开验收 |

---

## 仓库目录结构

```text
y700-gen3-ipados/
├── AGENTS.md                          # AI 编程助手硬红线规范（严禁持久化刷 boot、严禁乱碰分区、强制纯内存引导与静音）
├── board.toml                         # UniXNU schema v2 板级配置（默认 ipados-27.0.1-24A446）
├── configs/tb321fu_ipados27_defconfig # arm64e 4K iPadOS 27 内核 defconfig（Data UUID 自动同步）
├── docs/                              # 阶段性进展路线图、0→1 建盘教程、纯 RAM 引导与遥测、Check27 签名协查与救砖指南
├── dts/tb321fu.dts                    # 实机验证的 TB321FU 设备树
├── firmware/mu-silicium/              # TB321FU UEFI 板级包（Platforms/Lenovo/tb321fuPkg，内置 ENABLE_SECUREBOOT=0）
├── upstream-pins.toml                 # 经远端核验的全部上游仓库 URL 与精确 40 位 commit 锁定表
├── local.toml.example                 # 本地 UniXNU 工作区覆盖模板（复制为 local.toml）
├── proprietary-files.txt              # 需从自有设备提取的 24 项专有固件清单与 SHA-256
├── package/                           # 板级内核驱动（DPU 120/165Hz RGhA 直出/触控/GPU/背光/ADSP/传感器/电池/IOAudio2/无线/USB）
├── patches/                           # XNU 12377 iPadOS 补丁集、动态双/三系统 "ipados" ShengUfs 硬锁补丁及驱动补丁
├── scripts/                           # 一键依赖同步、UEFI/内核/vroot/运行时构建、双/三系统离线 GPT 规划、12 项护栏写盘与 Gate-2 打包脚本
├── tools/                             # 离线纯 RAM GPT 切换桩 (tb321fu-gpt-ramrec) 与 Check27 前台/限时诊断工程套件
└── tests/                             # 500+ 个宿主机 Python 单测、C/C++ ASan+UBSan 硬件状态机仿真与洁净仓完整性审计测试
```

---

## 快速构建与纯内存体验流程（概览）

> 完整操作前置备份、双系统/三系统 GPT 划区细节与回滚步骤请务必先阅读 **[docs/FIRST_TIME_INSTALL.md](docs/FIRST_TIME_INSTALL.md)**。

### 1. 工作区布局与上游依赖一键锁定

建议在空工作目录（如 `workspace/`）下检出本仓库并自动同步精确锁定的上游源码树：

```bash
mkdir -p workspace && cd workspace
git clone https://github.com/Nothing1024/y700-gen3-ipados.git
cd y700-gen3-ipados
cp local.toml.example local.toml

# 一键克隆并检出 upstream-pins.toml 中全部锁定版上游仓库/子模块，并自动覆盖 tb321fuPkg
python3 scripts/sync-tb321fu-deps.py --sync
python3 scripts/sync-tb321fu-deps.py --check
```

### 2. 提取本机专有固件与构建 UEFI

```bash
# 从已 Root 的自有 TB321FU 原厂 Android 只读提取全部 24 项固件与 14 份传感器配置（或传 --stock-image-dir 从 9008 包提取）
python3 scripts/extract-tb321fu-blobs.py --serial <DEVICE_SERIAL>
python3 scripts/stage-tb321fu-adreno-fw.py

# 构建 TB321FU UEFI (SILICIUM_UEFI.fd + TianoCompress，内置 --cmd-len 32768 长路径保护)
env -u SDKROOT python3 scripts/build-tb321fu-uefi.py
```

### 3. 准备 iPadOS 27.0.1 (`24A446`) 运行时、Data Seed、系统卷与内核

将官方 iPadOS 27.0.1（`24A446`，`iPad17,3` / `J820AP`）IPSW 交由 `UniXNU` 解包后：

```bash
# 1) 首次执行 defconfig（解包 24A446 IPSW 内核缓存、TrustCache 与 DMG）
cd ../refs/UniXNU
export PATH="/opt/homebrew/opt/llvm/bin:$PATH"
env -u SDKROOT ./unixnu defconfig tb321fu_ipados27_defconfig -D ../../y700-gen3-ipados --os ipados-27

# 2) 一键构建 .cache/ipados27-runtime、NativeMetal V2 (ios27 4K)、48G Data Seed 并自动将 Data UUID 写回 defconfig
cd ../../y700-gen3-ipados
env -u SDKROOT python3 scripts/stage-tb321fu-ipados27-runtime.py

# 3) 按同步后的 Data UUID 正式配置并构建 arm64e 4K 内核（自动暂存 QcomIris / QcaBluetooth / Ath12kWifi）
cd ../refs/UniXNU
env -u SDKROOT ./unixnu defconfig tb321fu_ipados27_defconfig -D ../../y700-gen3-ipados --os ipados-27
env -u SDKROOT ./unixnu build kernel -D ../../y700-gen3-ipados --os ipados-27

# 4) RSA-3072 验签并流式生成双窗口 .vroot (OS + SystemOS)，打包精确 15,753,805,824 B (3,756 x 4 MiB) userdata-root.img
cd ../../y700-gen3-ipados
env -u SDKROOT python3 scripts/make-tb321fu-ipados27-vroots.py --build-userdata
```

### 4. 打包静音限时/交互镜像并纯内存启动（`fastboot boot` ONLY）

完成 `ipados` 分区划分（`sda17` 双系统或 `sda18` 三系统）并通过 `scripts/stream-tb321fu-ipados-root.py` 写入 `userdata-root.img` 后（详见 [FIRST_TIME_INSTALL.md](docs/FIRST_TIME_INSTALL.md)）：

```bash
# 打包 Gate-2 静音镜像（默认不启动外放功放；生成一次性 *_initdata.img 与日常 *_live.img）
# --autoreset 180 表示 180 秒后自动暖重启回 Android，防止未配对状态下卡在实验系统
env -u SDKROOT python3 scripts/pack-tb321fu-ipados27-gate2.py --tag stage_preview --muted --autoreset 180

# 【仅限首次建盘执行 1 次】初始化 48 GiB APFS Data 卷：
bash scripts/boot-tb321fu-ipados27.sh --serial <DEVICE_SERIAL> \
  --image ../out_images/tb321fu_ipados27_stage_preview_initdata.img --allow-one-time-initdata

# 【后续所有测试均使用 *_live.img 纯内存启动】（脚本自动拦截 flash 与误传 initdata）：
bash scripts/boot-tb321fu-ipados27.sh --serial <DEVICE_SERIAL> \
  --image ../out_images/tb321fu_ipados27_stage_preview_live.img
```

---

## 致谢与许可

本项目基于并致谢以下开源社区工作：
- [UniXNU](https://github.com/UniXNU/UniXNU) 及 `UniXNU-sm8650-common`、`UniXNU-sheng`、`UniXNU-caihong`、`UniXNU-qvanise`
- `NativeMetal`、`NativeIOA2Audio`、`AppleAuthStore`、`Mu-Silicium`、`Ath12kWifi`、`QcaBluetooth`、`QcomIris`、`ShengUfs`
- 同机型日用级姊妹仓：[Nothing1024/y700-gen3-macos](https://github.com/Nothing1024/y700-gen3-macos)

除非个别文件另有 SPDX 声明，本仓库源码采用 **BSD-2-Clause-Patent** 许可证发布，详见 [`LICENSE`](LICENSE)。

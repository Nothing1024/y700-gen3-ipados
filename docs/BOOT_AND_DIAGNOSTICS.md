<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# 纯内存启动（`fastboot boot`）与限时遥测诊断指南

> [!IMPORTANT]
> **阶段性实验须知**：当前 iPadOS 27.0.1 移植尚未达到日用级别，**仅支持 `fastboot boot` 纯内存零写盘启动**。不刷写任何引导分区，重启即回原厂 Android 16。

---

## 一、三种 Gate-2 打包模式对比

`scripts/pack-tb321fu-ipados27-gate2.py` 提供三种外设与静音策略：

| 模式参数 | ADSP / 传感器 / 真实电池 | 双 `AW88461` 扬声器功放 | 适用场景 |
|---|:---:|:---:|---|
| 默认（无 `--muted`/`--full`） | 关闭（`adsp=0 battery=0`） | **关闭（100% 物理静音）** | 最小显示/GPU/无线内核基线二分对照（如 `quiet24`） |
| **`--muted`（推荐默认）** | **开启（`adsp=2 battery=1`）** | **关闭（100% 物理静音）** | 日常实验调试：既有自动亮度、旋转、霍尔与真实电池，又彻底杜绝扬声器异常发声 |
| `--full` | 开启（`adsp=2 battery=1`） | 开启（`audio=1`） | 仅限单独调试 `NativeIOA2Audio` 音频链路时显式使用 |

### 1. 打包带自动回程保护的限时体验镜像（推荐，无需按电源键强退）

在未完成主机 iOS Lockdown 信任配对前，主机无法从外部发指令远程重启 iPadOS；带上 `--autoreset 180` 可让内核看门狗在 180 秒后自动暖重启回 Android：

```bash
env -u SDKROOT python3 scripts/pack-tb321fu-ipados27-gate2.py \
  --tag preview180 --live-only --muted --autoreset 180
```

### 2. 打包无时限现场交互镜像（`--autoreset 0`）

仅在你本人守在平板旁看屏手动交互时使用（退出时按住电源键重启即可返回 Android）：

```bash
env -u SDKROOT python3 scripts/pack-tb321fu-ipados27-gate2.py \
  --tag interactive --live-only --muted --autoreset 0
```

---

## 二、安全执行纯内存启动

```bash
export SERIAL="<DEVICE_SERIAL>"

# 1. 只读体检宿主机与设备状态
python3 scripts/check-tb321fu-prereqs.py --serial "$SERIAL" \
  --image ../out_images/tb321fu_ipados27_preview180_live.img

# 2. 进入 Fastboot 并纯内存拉起（启动脚本会自动拦截 *_initdata.img 与哈希不符镜像）
adb -s "$SERIAL" reboot bootloader
bash scripts/boot-tb321fu-ipados27.sh \
  --serial "$SERIAL" \
  --image ../out_images/tb321fu_ipados27_preview180_live.img
```

正常启动时，约 `16 秒` 主机 USB 会枚举出 Apple iPad 设备（`idVendor=0x05ac / 1452`），约 `71 秒` `lockdownd` `QueryType` 就绪。

---

## 三、31 副本 ECC Ramoops 控制台与 CRC 摘要离线解码

重要调试结论：**Gate-2 镜像切勿附加 `serial=3`**（iPadOS 27 下 `serial=3` 会在 `console_init()` 后切走 `vcputc_options` 导致 Ramoops 截断；如需详细内核文本仅加 `--extra-arg=-v`）。

限时镜像（如 `--autoreset 95 --extra-arg=tb-g2=1`）自动暖重启回 Android 16 后，可在不重新初始化 Data 的前提下从 `/sys/fs/pstore/pmsg-ramoops-0` 拉取 31 副本容错缓冲区并在宿主机解码：

```bash
# 1. 在 Android 下只读拉取 pstore 记录
adb -s "$SERIAL" shell "su -c 'cat /sys/fs/pstore/pmsg-ramoops-0'" > /tmp/ipados27_pmsg.bin

# 2. 离线运行逐 bit 多数表决与 CRC32 SUM3/SUM4 摘要解码器
env -u SDKROOT python3 scripts/decode-tb321fu-ipados27.py /tmp/ipados27_pmsg.bin
env -u SDKROOT python3 scripts/tb321fu_ipados27_display.py /tmp/ipados27_pmsg.bin
```

解码器输出的关键指标含义：
- `compact_ok: true`：末尾 12 帧内正反互补的 256 字节摘要通过 CRC32 校验；
- `accepted / retire / direct`：显示请求接收数、退帧数与 `RGBA16F` DPU 硬件直接扫描输出帧数；
- `link1_mHz / link2_mHz`：双 DSI 接口硬件帧计数器实测物理扫描刷新率（如 `120033` = `120.033 Hz`）；
- `en0 / scans / bss` 与 `btControl / btChannel / btActive`：无线网卡与蓝牙 UART.SK 通道在线及扫描状态。

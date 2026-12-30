<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# 安全红线、常见问题（FAQ）与回滚救砖指南

## 一、不可逾越的安全红线

1. **为什么本仓库不提供持久化刷写 `boot_<slot>` 的双/三系统菜单？**
   - **因为当前 iPadOS 27.0.1 移植只是阶段性工作，远未达到日用级别**（存在视频硬解未交图、空载高发热等问题）。
   - 只使用 `fastboot boot` 纯内存引导意味着：**原厂引导链 0 改动**，哪怕实验内核卡死或没电，只要长按电源键强制重启（或等待 `--autoreset` 计时到期），100% 自动回到完好无损的 Android 16（或你在 `y700-gen3-macos` 下配置的引导菜单）。
2. **绝对禁止触碰的操作**：
   - 严禁向 `recovery_a` / `recovery_b` 刷入任何内核镜像（GKI v4 机型无独立 `recovery_ramdisk`，刷错会破坏离线救砖通道）；
   - 严禁触碰 `persist`、`fsg`、`modemst1/2`、`devinfo`、`frp`、`keystore`、`bluetooth_*`、`pre` 等身份与校准分区；
   - 严禁执行 `fastboot erase misc` 或在非全原厂分区状态下执行 `fastboot flashing lock`；
   - 严禁在初始化完 APFS Data 后再次启动 `*_initdata.img`（会直接清空已有的 48 GiB Data 卷）。

---

## 二、常见问题（FAQ）

### Q1：我已经按 `y700-gen3-macos` 装了 150 GiB（或 32 GiB）的 macOS 27.3，能不删 macOS 直接体验这个 iPadOS 仓吗？
**完全可以。** 本仓库的 `ShengUfs` 分区锁与 `scripts/plan-tb321fu-ipados-gpt.py --mode triboot` 专为共存设计：
- 它会保持你现有的 `sda17 ("unixnu")` 起始和结束 LBA 一字不动，仅从前方 Android `sda16` 尾部划出 `sda18 ("ipados")`；
- iPadOS 内核启动时物理硬锁只允许读写 `sda18 ("ipados")`，Android `sda16` 和 macOS `sda17` 在驱动 SCSI 层均被彻底隔离。

### Q2：我没装 macOS，只想在原厂 Android 上划一个区跑 iPadOS 实验镜像，支持吗？
**支持。** 使用 `scripts/plan-tb321fu-ipados-gpt.py --mode dualboot --gib 64` 即可在 `LUN0` 末尾划出 `sda17 ("ipados")`；内核动态分区锁会自动识别 `sda17` 上的 `"ipados"` 分区并锁死其边界。

### Q3：编译 `pack-tb321fu-ipados27-gate2.py` 时提示 `Data seed UUID mismatch` 怎么办？
这是内置的防卡启动护栏：iPadOS 27 `CONFIG_XNU_OWNER_DATA_MOUNT=y` 会把 `data-ipados27-48g.dbr` 的 APFS Volume UUID 编进 XNU `kern_exec.o`。
- 运行一次 `env -u SDKROOT python3 scripts/stage-tb321fu-ipados27-runtime.py`，它会自动把你本地 Data Seed 的 UUID 同步进 `configs/tb321fu_ipados27_defconfig` 并清理旧 `kern_exec.o`；
- 随后回到 `../refs/UniXNU` 重新执行 `./unixnu defconfig ... && env -u SDKROOT ./unixnu build kernel --os ipados-27` 即可。

### Q4：纯内存启动进入了 iPadOS，没有配对怎么退回 Android？
- 若使用了推荐的 `--autoreset 180`（或 `95`）限时镜像，等待计时结束即可自动暖重启回 Android；
- 若使用了 `--autoreset 0` 交互镜像，长按平板物理电源键约 10–12 秒强制重启，便会直接回到原厂活动槽系统。

---

## 三、无损回滚 GPT 分区与 9008 终极救砖

### 1. 纯内存一键回滚 `ipados` 分区回 Android `sda16`
在阶段 3 运行 `scripts/pack-tb321fu-gpt-ramrec.py` 时，已同步生成了 `ramrec_rollback_clear.img`：
1. 进入 Bootloader Fastboot 执行 `fastboot -s <SERIAL> boot .../ramrec/ramrec_rollback_clear.img`，即可在纯内存中将主备 GPT 原子恢复为你备份的 `gpt-primary.before` / `gpt-backup.before`；
2. 随后在离线 Recovery 环境中运行 `fsck.f2fs -f` / `resize.f2fs` 将 `sda16` 扩回原容量（或按需恢复备份）。

### 2. 官方 9008（EDL）终极保底
若因断电或人为误操作导致无法进入 Fastboot：
- 准备提前下载好的同版本官方 ZUXOS 9008 线刷包（如 `TB321FU_ZUX_1.5.10.184`）；
- 关机状态下按住音量加+音量减插入数据线进入 `Qualcomm HS-USB QDLoader 9008`，使用官方 QFIL / RSA 救砖工具恢复原厂固件（**切记不要勾选擦除校准/持久化身份分区的非标工程选项**）。

<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# 从零建盘、固件提取与洁净构建指南（`0 → 1`）

> [!IMPORTANT]
> **动手前必读：当前为阶段性实验项目，未达日用级别！**
> - 本流程会在你的 Y700 三代 UFS `LUN0` 末尾划出一块名为 **`ipados`** 的独立分区（推荐 `64 GiB`），但**完全不改动原厂 `boot_<slot>` / `recovery_<slot>` 引导分区**。
> - 如果你之前已经按 [`y700-gen3-macos`](https://github.com/Nothing1024/y700-gen3-macos) 装好了 macOS 27.3（`sda17 "unixnu"`），请使用本指南的 **`--mode triboot`（三系统模式）**，它会在保留 `sda17` macOS 100% 不动的前提下，从 Android `sda16` 尾部再划出 `sda18 ("ipados")`。
> - 如果你没有安装 macOS，只想体验 **Android 16 + iPadOS 27.0.1 双系统分区**，请使用 **`--mode dualboot`（双系统模式）**，它会划出 `sda17 ("ipados")`。

---

## 一、外部前置材料清单

1. **硬件与系统基线**：
   - 联想拯救者 Y700 第三代（`TB321FU` / `kirby`，`SM8650P`），Bootloader 已解锁，活动槽为 `_b`（`slot-successful:b=yes`），Android 已获取 Magisk / KernelSU Root（用于只读备份、提取本机固件与流式写入 `ipados` 分区）。
   - **同版本官方 9008 线刷包**（如 `TB321FU_ZUX_1.5.10.184`）：改写任何 GPT 分区表前必须保存在电脑本地作为救砖底线。
2. **开发宿主机（Apple Silicon Mac）**：
   - macOS 15+、Xcode（含 `iphoneos` / `macosx` SDK，`codesign`，`plutil`）、Python 3.11+、Rust 工具链（供 `NativeMetal V2` 编译 `arm64e-apple-ios`）、Homebrew 工具：`llvm`、`mtools`、`ninja`、`meson`、`pkg-config`、`android-platform-tools`。
3. **官方 Apple iPadOS 27.0.1 (`24A446`) IPSW 镜像**：
   - 对应机型 `iPad17,3`（`J820AP`），编译配置阶段由 `UniXNU` 读取解包。

---

## 二、阶段 0：100% 只读全量备份（严禁跳过）

连接平板开启 USB 调试（将 `<DEVICE_SERIAL>` 替换为你自己的序列号）：

```bash
export SERIAL="<DEVICE_SERIAL>"
mkdir -p ~/tb321fu-backups/$SERIAL

# 1. 备份 LUN0 主备 GPT（4K 扇区：主 GPT 6 扇区=24 KiB，备 GPT 5 扇区=20 KiB）
adb -s "$SERIAL" shell "su -c 'dd if=/dev/block/sda bs=4096 count=6 2>/dev/null'" > ~/tb321fu-backups/$SERIAL/sda-gpt-primary.bin
TOTAL_4K=$(adb -s "$SERIAL" shell "su -c 'blockdev --getsize64 /dev/block/sda'" | tr -d '\r' | awk '{print $1/4096}')
adb -s "$SERIAL" shell "su -c 'dd if=/dev/block/sda bs=4096 skip=$((TOTAL_4K - 5)) count=5 2>/dev/null'" > ~/tb321fu-backups/$SERIAL/sda-gpt-backup.bin

# 2. 备份原厂 boot_b、init_boot_b、recovery_b 与关键身份分区
for part in boot_b init_boot_b vendor_boot_b recovery_b persist fsg modemst1 modemst2 devinfo frp; do
  adb -s "$SERIAL" shell "su -c 'dd if=/dev/block/by-name/$part 2>/dev/null'" > ~/tb321fu-backups/$SERIAL/${part}.img
done

# （三系统用户必加）备份现有 macOS sda17 首扇区 SHNGROOT 头以便随时比对零改动：
# adb -s "$SERIAL" shell "su -c 'dd if=/dev/block/sda17 bs=4096 count=1 2>/dev/null'" > ~/tb321fu-backups/$SERIAL/sda17_shngroot_hdr.before
```

---

## 三、阶段 1：同步上游仓库、提取固件与构建 UEFI

```bash
mkdir -p workspace && cd workspace
git clone https://github.com/Nothing1024/y700-gen3-ipados.git
cd y700-gen3-ipados
cp local.toml.example local.toml

# 1. 一键同步全部锁定 commit 的上游仓库与子模块
python3 scripts/sync-tb321fu-deps.py --sync
python3 scripts/sync-tb321fu-deps.py --check

# 2. 只读提取本机 24 项专有固件（自动合并 PIL 分段 adsp.mbn / adsp_dtb.mbn）与 14 份传感器配置
python3 scripts/extract-tb321fu-blobs.py --serial "$SERIAL"
python3 scripts/stage-tb321fu-adreno-fw.py

# 3. 编译 TB321FU UEFI (SILICIUM_UEFI.fd + TianoCompress)
env -u SDKROOT python3 scripts/build-tb321fu-uefi.py
```

---

## 四、阶段 2：构建 iPadOS 27 运行时、Data Seed、内核与系统卷

```bash
# 1. 首次运行 defconfig 解包 24A446 IPSW（如本地已有 IPSW 可通过 UniXNU 参数或缓存目录提供）
cd ../refs/UniXNU
export PATH="/opt/homebrew/opt/llvm/bin:$PATH"
env -u SDKROOT ./unixnu defconfig tb321fu_ipados27_defconfig -D ../../y700-gen3-ipados --os ipados-27

# 2. 一键暂存固件、构建 .cache/ipados27-runtime、NativeMetal V2 (ios27 4K) 与 48G Data Seed
#    （脚本会自动提取新生成的 Data Seed APFS UUID 并写入 configs/tb321fu_ipados27_defconfig！）
cd ../../y700-gen3-ipados
env -u SDKROOT python3 scripts/stage-tb321fu-ipados27-runtime.py

# 3. 使用写回真实 Data UUID 后的 defconfig 正式编译 arm64e 4K 内核
cd ../refs/UniXNU
env -u SDKROOT ./unixnu defconfig tb321fu_ipados27_defconfig -D ../../y700-gen3-ipados --os ipados-27
env -u SDKROOT ./unixnu build kernel -D ../../y700-gen3-ipados --os ipados-27

# 4. RSA-3072 验签并计算 OS.vroot + SystemOS.vroot，打包精确 15,753,805,824 B (3,756 x 4 MiB) userdata-root.img
cd ../../y700-gen3-ipados
env -u SDKROOT python3 scripts/make-tb321fu-ipados27-vroots.py --build-userdata
```

---

## 五、阶段 3：离线规划并纯内存切换 `ipados` GPT 分区（双系统或三系统）

> [!CAUTION]
> **铁律（L-01）**：在 Recovery/RAM 环境执行 `resize.f2fs` 缩小 `sda16` 后，**绝不能先启动 Android 系统再去改 GPT**（否则 Android `fs_mgr` 会重新占满旧分区边界导致后续切表损坏文件系统）！必须在缩小 `f2fs` 的同一次离线流程中，直接 `fastboot boot` 纯内存 `ramrec_apply_bl.img` 原子写入主备新 GPT。

### 选项 A：双系统用户（仅 Android `sda16` + iPadOS `sda17 "ipados"` 64 GiB）

```bash
python3 scripts/plan-tb321fu-ipados-gpt.py \
  --mode dualboot --gib 64 \
  --primary-in ~/tb321fu-backups/$SERIAL/sda-gpt-primary.bin \
  --backup-in  ~/tb321fu-backups/$SERIAL/sda-gpt-backup.bin \
  --out-dir    ~/tb321fu-backups/$SERIAL/ipados-gpt-plan
```

### 选项 B：三系统用户（保留现有 macOS `sda17 "unixnu"` + 新增 iPadOS `sda18 "ipados"` 64 GiB）

```bash
# 脚本自动从备份的主 GPT 中识别你现有 sda17 ("unixnu", 32G 或 150G) 的精确起点，紧贴其前方划出 sda18 ("ipados")
python3 scripts/plan-tb321fu-ipados-gpt.py \
  --mode triboot --gib 64 \
  --primary-in ~/tb321fu-backups/$SERIAL/sda-gpt-primary.bin \
  --backup-in  ~/tb321fu-backups/$SERIAL/sda-gpt-backup.bin \
  --out-dir    ~/tb321fu-backups/$SERIAL/ipados-gpt-plan
```

生成无需 Docker 的纯内存离线 GPT 自检 / 写入 / 回滚镜像：

```bash
python3 scripts/pack-tb321fu-gpt-ramrec.py \
  --boot-img     ~/tb321fu-backups/$SERIAL/boot_b.img \
  --recovery-img ~/tb321fu-backups/$SERIAL/recovery_b.img \
  --plan-dir     ~/tb321fu-backups/$SERIAL/ipados-gpt-plan \
  --out-dir      ~/tb321fu-backups/$SERIAL/ipados-gpt-plan/ramrec
```

记录 `ipados-gpt-plan.json` 输出的 `safe_f2fs_shrink_bytes`、`ipados_partition.dev`（`/dev/block/sda17` 或 `/dev/block/sda18`）、`start_512` 与 `size_512`：
1. 清理 Android `/data/apex/decompressed` 临时解压包后重启至离线 Recovery/RAM 环境，对未挂载的 `sda16` 执行 `fsck.f2fs` 与 `resize.f2fs`（缩至 `safe_f2fs_shrink_bytes`）；
2. **不进 Android**，直接切入 Bootloader Fastboot：
   - 先纯内存自检：`fastboot -s "$SERIAL" boot .../ramrec/ramrec_check.img`
   - 校验通过后纯内存原子切换主备 GPT：`fastboot -s "$SERIAL" boot .../ramrec/ramrec_apply_bl.img`
3. 重启回 Android 16，确认 `sys.boot_completed=1`（三系统用户同时 `cmp` 校验 `sda17` 首扇区与备份 100% 一致）。

---

## 六、阶段 4：12 项护栏写入系统卷与一次性 Data 初始化

1. **先跑 `--dry-run` 预检全部 12 项硬件/分区名/LBA 护栏，通过后正式流式写入并全量回读校验 SHA-256**：

```bash
# 将 --target、--expected-start-512、--expected-size-512 替换为上一步 ipados-gpt-plan.json 中的精确值
python3 scripts/stream-tb321fu-ipados-root.py \
  --serial "$SERIAL" \
  --target /dev/block/sda17 \
  --expected-start-512 <START_512> \
  --expected-size-512 <SIZE_512> \
  --image ../refs/UniXNU/out/tb321fu/ipados-27.0.1-24A446/tb321fu_ipados27/userdata/userdata-root.img \
  --dry-run

# 确认 dry-run 全绿后，首次建盘使用 --wipe-data 写入（后续更新系统卷切记改用默认 --preserve-data）：
python3 scripts/stream-tb321fu-ipados-root.py \
  --serial "$SERIAL" \
  --target /dev/block/sda17 \
  --expected-start-512 <START_512> \
  --expected-size-512 <SIZE_512> \
  --image ../refs/UniXNU/out/tb321fu/ipados-27.0.1-24A446/tb321fu_ipados27/userdata/userdata-root.img \
  --wipe-data
```

2. **打包静音 Gate-2 镜像并执行唯一一次 `initdata` 纯内存引导**：

```bash
env -u SDKROOT python3 scripts/pack-tb321fu-ipados27-gate2.py --tag stage_v1 --muted --autoreset 180

adb -s "$SERIAL" reboot bootloader
bash scripts/boot-tb321fu-ipados27.sh --serial "$SERIAL" \
  --image ../out_images/tb321fu_ipados27_stage_v1_initdata.img \
  --allow-one-time-initdata
```

180 秒到期后设备会自动暖重启回原厂 Android 16。**此后你的 48 GiB APFS Data 卷已初始化完毕，未来每次启动请一律使用 `*_live.img`（详见 [BOOT_AND_DIAGNOSTICS.md](BOOT_AND_DIAGNOSTICS.md)），切勿再次运行 `*_initdata.img`！**

# AGENTS.md — AI 编程助手与贡献者安全红线规范（TB321FU iPadOS 27.0.1 阶段性实验仓）

本文件定义了使用 AI 编程助手或人工贡献者操作、开发本仓库时**不可逾越的硬性纪律**。

## 0. 项目定位与最高原则

1. **阶段性实验状态（非日用）**：本仓库移植的 **iPadOS 27.0.1（`24A446`）目前仅为阶段性工程成果，尚未达到日用级别**。与助手交互时必须如实告知用户当前的未闭环限制（`VideoToolbox -12911` 硬解交图未通、启动后高 CPU 占用、UI VSync 锁相与设置页无线列表待收口），严禁将当前镜像包装或承诺为“日用稳定版”。
2. **严禁刷写持久化引导（Pure-RAM `fastboot boot` ONLY）**：
   - 本仓库**只允许使用 `fastboot -s <SERIAL> boot <IMAGE>`**（或 `bash scripts/boot-tb321fu-ipados27.sh`）进行纯内存零写盘引导；
   - **严禁**对 `boot_a`、`boot_b`、`init_boot_*`、`vendor_boot_*`、`recovery_*` 执行 `fastboot flash`；
   - 推荐默认保留 `--autoreset 95..180` 限时暖重启参数，确保实验系统在任何无响应或未配对 `lockdownd` 情形下均能自动返回 Android 16。

## 1. 硬件、分区与数据红线

1. **强制显式序列号**：每一条 `adb` 与 `fastboot` 命令**必须**显式携带 `-s <DEVICE_SERIAL>`，严禁无目标广播执行。
2. **身份与救砖分区绝对禁碰**：
   - 严禁写入、擦除或改名：`persist`、`fsg`、`modemst1`、`modemst2`、`devinfo`、`frp`、`keystore`、`bluetooth_a/b`、`pre`、`xbl*`、`abl*`、`tz*`、`hyp*`、`recovery_a/b`；
   - 严禁执行 `fastboot erase misc`、`fastboot flashing lock`。
3. **多系统存储物理隔离**：
   - iPadOS 27 仅允许落盘在 GPT 分区名严格为 **`ipados`** 的独立高地址分区上（双系统为 `sda17`，与 `y700-gen3-macos` 共存的三系统为 `sda18`）；
   - **严禁触碰** Android `sda16` (`userdata`) 以及三系统下已存在的 macOS `sda17` (`unixnu`)；
   - 写入或升级 `userdata-root.img` 必须通过 `scripts/stream-tb321fu-ipados-root.py`（执行全部 12 项设备/分区护栏，默认 `--preserve-data`）。
4. **保护已初始化的 APFS Data 卷**：
   - `*_initdata.img`（含 `data-reset=1`）**仅允许在首次 `0 → 1` 建盘时启动一次**；
   - 一旦 Data 卷已初始化，后续所有引导**必须且只能**使用 `*_live.img`，严禁再次传入 `data-reset=1` 或 `--wipe-data`。
5. **默认静音纪律**：
   - 打包脚本默认采用静音配置（不传入 `audio=1` 扬声器功放开关，或使用 `--muted` 仅开 ADSP/传感器/电池而不拉起外放），未经用户明确要求解除静音前，禁止开启外放测试音。

## 2. 构建、测试与开源合规纪律

1. **清除宿主 `SDKROOT` 污染**：所有内核构建、运行时暂存、打包与单测命令必须在 `env -u SDKROOT` 下运行。
2. **严禁提交专有二进制与个人隐私信息**：
   - 严禁将任何 Qualcomm/Lenovo 固件（`.bin`/`.mbn`/`.fw`/`.elf`/`.tlv`/传感器 JSON/`FirmwareBytes.inc`/`Nt01ZapImage.h`）、Apple IPSW 提取文件（TrustCache、kernelcache、DMG、系统可执行文件/plist）或 `.cache/`、`out_images/` 提交入库；
   - 严禁在代码、测试或文档中写入真实平板序列号、个人本机绝对路径（如 `/Users/<name>/...`）或私有凭证。
3. **提交前必跑门禁**：
   ```bash
   env -u SDKROOT python3 -m unittest discover -s tests -p 'test_*.py'
   env -u SDKROOT bash scripts/test-tb321fu-backlight.sh
   env -u SDKROOT bash scripts/test-tb321fu-scanout.sh
   env -u SDKROOT bash scripts/test-tb321fu-battery.sh
   ```

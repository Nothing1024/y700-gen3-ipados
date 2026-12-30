<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# TB321FU iPadOS 27.0.1 (`24A446`) 工程踩坑与防重犯清单

本页汇总从 macOS 27.3 开源复盘与 iPadOS 27.0.1 实机 Bring-up 中沉淀的关键硬件/内核结论，防止后续开发重踩旧坑：

1. **L-01：`f2fs-shrink` 后严禁在改写 GPT 前启动 Android**
   - 缩小 `sda16` F2FS 文件系统后必须**直接**在同一次离线流程切入 Fastboot `fastboot boot ramrec_apply_bl.img` 原子更新主备 GPT；一旦中途启动 Android，`fs_mgr` / F2FS 会重新触碰旧末尾块，再切小 GPT 会造成挂载失败。
2. **L-02：12 GiB DRAM + 4 KiB 页必须配置 `vm_compression_limit=262144`**
   - 在 `owned_memory_size=0x300000000`（12 GiB）与 4 KiB 页组合下，不限制压缩池上限会导致 XNU `kmem_range_init` 申请 12.6 GiB compressor VA 超出 9.7 GiB 虚拟地址空洞触发 `vm_kern.c:3262` panic。
3. **L-03：Gate-2 严禁传 `serial=3`，仅用 `-v` + 31 副本 ECC Ramoops**
   - iPadOS 27 路径未启用 `console_mirror=true`，传入 `serial=3` 会在 `console_init()` 后切走 `vcputc_options` 导致 `0xA2000000` Ramoops 停留在早期启动头；提取日志应使用 31 个 `0x8000` 帧的 `T3BLOG01` 逐 bit 多数表决解码（`scripts/decode-tb321fu-ipados27.py`）。
4. **L-04：SM8650 Lucid OLE `DISP_CC_PLL0` 165 Hz 动态锁存位**
   - 在 `PLL_RESET_N=1` 已运行态改写 `PLL_L_VAL` 时，SM8650 Lucid OLE PLL 必须额外置位 `USER_CTL` `BIT(14)|BIT(13)` 动态锁存，否则 `MDP_CLK` 会锁死在 `325.24 MHz` 引发第 `181.8` 扫描行 FIFO 欠载（下部 90% 白屏）。
5. **L-05：`24A446` `CoreBrightness` 唤醒黑屏与 `UniXNUAppSync` 修复**
   - `24A446` 在 `vmm-present=1` 路径下缺少 `CBFrameLink` 亮屏回调会导致锁屏唤醒后背光保持为 0；须由 `scripts/appsync/Tb321fuBacklightMode.m` 配合 `Tb321fuBacklight.cpp` KTZ8866 I2C 兜底恢复。
6. **L-06：Union / `bindfs` `vnode_rele_ext` 负引用崩溃**
   - iPadOS 27 `NGPUADD2` 通过 union/`bindfs` 覆盖挂载 `/usr/sbin/bluetoothd` 等路径时，原始 `vfs_attrlist.c` 与 `rootvnode` 路径存在额外释放导致负引用 panic，必须保留 `ipados/tb321fu-ipados27-union-bindfs-vnode-ref.patch` 与 `tb321fu-ipados27-rootvnode-union-refcount.patch`。
7. **L-07：EDK II 长工作区路径 `@cc_resp.txt` 宏吞噬与 `ENABLE_SECUREBOOT=0`**
   - `SiliciumPkg.dsc.inc` 无条件展开 `-D ENABLE_SECUREBOOT=$(ENABLE_SECUREBOOT)`；当宿主机目录层级较深超过 EDK II 默认 `4096` 字符命令阈值切入响应文件模式时，未定义宏会吞掉后续编译参数。本仓已在 `board.toml` + `tb321fu.dsc` 双层固化 `ENABLE_SECUREBOOT=0` 并在 `build-tb321fu-uefi.py` 默认注入 `--cmd-len 32768`。
8. **L-08：`ArmSmmu4KLiveResult` 跨版本结构体大小差异**
   - `libAdreno740.a`（GPU SMMU 提供方）与 `IrisMmu.c`（Iris33 调用方）共享 `ArmSmmu4KLive.h` 栈返回结构体；`upstream-pins.toml` 已将内核侧 `Adreno740-kernel` 与 `ArmSmmu4K-kernel` 显式锁定在匹配的 commit，并由 `tb321fu_ipados27_iris_abi.py` 在编译期强制追踪 `-MD` 实际头文件 SHA-256，杜绝静默 ABI 错位。

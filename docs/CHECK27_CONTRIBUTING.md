<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->
# `Check27` 前台 Xcode 工程社区协查指南（攻关 `VideoToolbox -12911`）

如 [`STATUS_AND_ROADMAP.md`](STATUS_AND_ROADMAP.md) 所述，当前阻碍本移植走向日用的头号技术卡点是：**驱动层 `QcomIris` 硬件解码输出像素已逐字节核验正确，但在无签名的后台限时进程中调用系统 `VideoToolbox` / `AVAssetReader` 仍返回 `-12911` / `-11800` 零图**。

由于后台无人值守进程没有 `UIWindowScene` 前台视图层级与完整媒体权限，我们亟需**具备正常 Apple 开发者签名条件与同款 TB321FU 设备**的开发者，在真实前台窗口运行本仓库随附的 `Check27` 诊断套件协助对比！

---

## 一、宿主机离线自检与导出干净 Xcode 工程

[`tools/tb321fu-check27/`](../tools/tb321fu-check27/README.md) 纯由本地 C / Objective-C / Metal 源码与合成静音测试流构成（零网络请求、零音频外放、零隐私采集，内置合规 `PrivacyInfo.xcprivacy`）。

### 1. 在 Mac 上运行离线编译与参考像素校验

```bash
cd tools/tb321fu-check27
env -u SDKROOT python3 -B verify.py
env -u SDKROOT python3 -B verify.py --host-test
```

### 2. 导出带 `VideoToolbox` 共池观察与显示层首帧对照的 Xcode 工程

将 `--preview-project` 指向**仓库目录之外**的一个新建路径（避免把个人签名配置污染进 git 工作树）：

```bash
# 方案 A：导出带 VT 首帧无图共池属性诊断的工程
env -u SDKROOT python3 -B tools/tb321fu-check27/verify.py \
  --preview-vt-pool --preview-project "$HOME/TB321FU-Check27-Pool"

# 方案 B：导出带 AVSampleBufferDisplayLayer 前台显示层首帧对照的工程
env -u SDKROOT python3 -B tools/tb321fu-check27/verify.py \
  --preview-renderer --preview-project "$HOME/TB321FU-Check27-Renderer"
```

---

## 二、真机前台实测与反馈步骤

1. 以 `--autoreset 0 --muted` 纯内存引导平板进入 iPadOS 27.0.1 桌面，通过 USB 连接 Mac 并在平板上点击「信任此电脑」完成配对；
2. 用 Xcode 打开刚导出的 `$HOME/TB321FU-Check27-Pool/Check27.xcodeproj`（或 `Renderer`），在 **Signing & Capabilities** 中选择你自己的 Apple Developer Team 并修改为唯一的 Bundle Identifier，编译运行到平板前台；
3. 依次点击页面内的：
   - **「检查图像、视频和 GPU」**（记录 `IOSurface` 直接分配、`BGRA`/`420v` 共享缓冲池、H.264/HEVC 首帧回调码与 Metal Blit 读回结果）；
   - **「检查系统解码 · 720p」** 或 **「检查显示层首帧」**（分别观察「灰阶对照」「H.264」「HEVC」三路在前台窗口中是否出图、具体回调错误码、`CVPixelBufferPool` 是否含有 `IOSurface` 键以及人工目视结果）；
   - **在色条区单指/多指拖动列表**（记录 `CADisplayLink` 相邻回调间隔与主线程入口分布）。
4. 欢迎直接在 GitHub Issue 中贴出页面显示的数值摘要（不含任何个人设备序列号或账号信息）：
   - **若前台窗口能够正常出图**：即可锁定此前零图系后台无窗口进程的会话/权限限制；
   - **若前台窗口同样报 `-12911` 无图**：凭共池 `IOSurface` 属性与 `Renderer` 灰阶对照结果即可直接定位 `VtHost.cpp` 与 `CoreVideo` 共享表面交付环节！
